from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy.orm import Session

from cruds.db import (
    EvalDefinition,
    EvalPrompt,
    EvalPromptRun,
    EvalPromptRunStatus,
    EvalRun,
    EvalRunStatus,
    MessageRequestStatus,
    MessageRequests,
    SessionLocal,
)
from endpoints.schemas import EvalPromptInput
from services.agent_targets import (
    list_background_agents as list_compatible_automation_agents,
    validate_background_agent as validate_automation_agent,
)
from services.conversation_responses import (
    build_completed_final_response_from_messages,
)
from services.message_queue import message_queue_service

logger = logging.getLogger(__name__)

EVAL_POLL_INTERVAL_SECONDS = 2
EVAL_REQUEST_POLL_INTERVAL_SECONDS = 1
EVAL_MAX_WORKER_COUNT = 20


def normalize_eval_worker_count(value: int | None) -> int:
    if value is None:
        return 1
    return max(1, min(EVAL_MAX_WORKER_COUNT, int(value)))


def get_eval_by_id(db: Session, eval_id: str) -> EvalDefinition | None:
    return (
        db.query(EvalDefinition)
        .filter(EvalDefinition.eval_id == eval_id)
        .first()
    )


def get_eval_run_by_id(db: Session, run_id: str) -> EvalRun | None:
    return db.query(EvalRun).filter(EvalRun.run_id == run_id).first()


def list_eval_prompts(db: Session, eval_id: str) -> list[EvalPrompt]:
    return (
        db.query(EvalPrompt)
        .filter(EvalPrompt.eval_id == eval_id)
        .order_by(EvalPrompt.position.asc(), EvalPrompt.created_at.asc())
        .all()
    )


def list_eval_prompt_runs(db: Session, run_id: str) -> list[EvalPromptRun]:
    return (
        db.query(EvalPromptRun)
        .filter(EvalPromptRun.run_id == run_id)
        .order_by(EvalPromptRun.position.asc(), EvalPromptRun.created_at.asc())
        .all()
    )


def replace_eval_prompts(
    db: Session,
    *,
    evaluation: EvalDefinition,
    prompts: Iterable[EvalPromptInput],
) -> list[EvalPrompt]:
    (
        db.query(EvalPrompt)
        .filter(EvalPrompt.eval_id == evaluation.eval_id)
        .delete()
    )
    created: list[EvalPrompt] = []
    for index, prompt in enumerate(prompts):
        prompt_meta = dict(prompt.meta or {})
        if "expected_output" in prompt.model_fields_set:
            if prompt.expected_output is None:
                prompt_meta.pop("expected_output", None)
            else:
                prompt_meta["expected_output"] = prompt.expected_output
        row = EvalPrompt(
            prompt_id=str(uuid.uuid4()),
            eval_id=evaluation.eval_id,
            position=index,
            name=(prompt.name or "").strip() or None,
            prompt_text=prompt.prompt_text.strip(),
            meta=prompt_meta,
        )
        db.add(row)
        created.append(row)
    return created


def list_eval_compatible_agents() -> list[dict[str, Any]]:
    return list_compatible_automation_agents()


def create_eval_run(
    db: Session,
    *,
    evaluation: EvalDefinition,
    workspace_id: str,
    prompts: list[EvalPrompt],
    worker_count: int,
    started_by: str,
    started_by_email: str,
) -> EvalRun:
    resolved_agent_id, request_model_key = validate_automation_agent(
        evaluation.agent_id
    )
    effective_worker_count = normalize_eval_worker_count(worker_count)
    run = EvalRun(
        run_id=str(uuid.uuid4()),
        eval_id=evaluation.eval_id,
        workspace_id=workspace_id,
        started_by=started_by,
        agent_id=resolved_agent_id,
        status=EvalRunStatus.PENDING,
        worker_count=effective_worker_count,
        total_prompts=len(prompts),
        pending_prompt_count=len(prompts),
        completed_prompt_count=0,
        failed_prompt_count=0,
        meta={
            **(evaluation.meta or {}),
            "request_model_key": request_model_key,
            "started_by_email": started_by_email,
        },
    )
    db.add(run)
    db.flush()

    for prompt in prompts:
        db.add(
            EvalPromptRun(
                prompt_run_id=str(uuid.uuid4()),
                run_id=run.run_id,
                prompt_id=prompt.prompt_id,
                position=prompt.position,
                prompt_name=prompt.name,
                prompt_text=prompt.prompt_text,
                status=EvalPromptRunStatus.PENDING,
                meta={
                    **(prompt.meta or {}),
                    "eval_id": evaluation.eval_id,
                },
            )
        )
    return run


def refresh_eval_run_state(
    db: Session,
    *,
    run: EvalRun,
    default_error_message: str | None = None,
) -> EvalRun:
    prompt_runs = list_eval_prompt_runs(db, run.run_id)
    completed_count = sum(
        1
        for item in prompt_runs
        if item.status == EvalPromptRunStatus.COMPLETED
    )
    failed_count = sum(
        1
        for item in prompt_runs
        if item.status == EvalPromptRunStatus.FAILED
    )
    pending_count = max(0, len(prompt_runs) - completed_count - failed_count)
    run.total_prompts = len(prompt_runs)
    run.completed_prompt_count = completed_count
    run.failed_prompt_count = failed_count
    run.pending_prompt_count = pending_count

    if len(prompt_runs) == 0:
        run.status = EvalRunStatus.FAILED
        run.completed_at = run.completed_at or datetime.now()
        run.error_message = default_error_message or "Eval has no prompts."
        return run

    if pending_count > 0:
        run.status = (
            EvalRunStatus.PROCESSING
            if run.started_at
            else EvalRunStatus.PENDING
        )
        if default_error_message:
            run.error_message = default_error_message
        return run

    run.completed_at = run.completed_at or datetime.now()
    if failed_count > 0:
        run.status = EvalRunStatus.FAILED
        if not run.error_message:
            run.error_message = (
                default_error_message
                or "One or more prompts failed."
            )
    else:
        run.status = EvalRunStatus.COMPLETED
        run.error_message = None
    return run


async def _sleep_poll_interval() -> None:
    await asyncio.sleep(EVAL_REQUEST_POLL_INTERVAL_SECONDS)


async def wait_for_prompt_request_completion(
    *,
    conversation_id: str,
    request_id: str,
) -> tuple[str, str | None]:
    terminal_states = {
        MessageRequestStatus.COMPLETED: ("completed", None),
        MessageRequestStatus.FAILED: ("failed", None),
        MessageRequestStatus.CANCELLED: ("cancelled", None),
    }

    while True:
        db = SessionLocal()
        try:
            request_row = (
                db.query(MessageRequests)
                .filter(
                    MessageRequests.request_id == request_id,
                    MessageRequests.conversation_id == conversation_id,
                )
                .first()
            )
            if request_row is None:
                return "failed", "Queued request could not be found"

            status = request_row.status
            if status in terminal_states:
                status_value, _ = terminal_states[status]
                detail = request_row.error_message
                meta = (
                    request_row.meta
                    if isinstance(request_row.meta, dict)
                    else {}
                )
                if not detail and isinstance(meta.get("error_message"), str):
                    detail = meta.get("error_message")
                return status_value, detail
        finally:
            db.close()

        await _sleep_poll_interval()


class EvalService:
    def __init__(self) -> None:
        self._processing = False
        self._poller_task: asyncio.Task | None = None
        self._run_tasks: dict[str, asyncio.Task] = {}

    async def start(self) -> None:
        if self._processing:
            return
        self._processing = True
        self._poller_task = asyncio.create_task(self._run())
        logger.info("Eval service started")

    async def stop(self) -> None:
        if not self._processing:
            return
        self._processing = False
        if self._poller_task:
            self._poller_task.cancel()
            try:
                await asyncio.wait_for(self._poller_task, timeout=5.0)
            except asyncio.CancelledError:
                logger.info("Eval service poller cancelled")
            except asyncio.TimeoutError:
                logger.warning(
                    "Eval service poller did not stop within timeout"
                )
        for task in list(self._run_tasks.values()):
            task.cancel()
        self._run_tasks.clear()
        logger.info("Eval service stopped")

    async def kickoff_run(self, run_id: str) -> None:
        self._ensure_run_task(run_id)

    def _ensure_run_task(self, run_id: str) -> bool:
        existing = self._run_tasks.get(run_id)
        if existing and not existing.done():
            return False
        task = asyncio.create_task(self._process_run(run_id))
        self._run_tasks[run_id] = task
        task.add_done_callback(
            lambda _task, rid=run_id: self._run_tasks.pop(rid, None)
        )
        return True

    async def _run(self) -> None:
        while self._processing:
            try:
                await self.sync_eval_runs_once()
                await asyncio.sleep(EVAL_POLL_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unexpected eval service failure")
                await asyncio.sleep(EVAL_POLL_INTERVAL_SECONDS)

    async def sync_eval_runs_once(self, limit: int = 10) -> int:
        db = SessionLocal()
        try:
            rows = (
                db.query(EvalRun)
                .filter(
                    EvalRun.status.in_(
                        [EvalRunStatus.PENDING, EvalRunStatus.PROCESSING]
                    )
                )
                .order_by(EvalRun.created_at.asc())
                .limit(limit)
                .all()
            )
            launched = 0
            for row in rows:
                if self._ensure_run_task(row.run_id):
                    launched += 1
            return launched
        finally:
            db.close()

    async def _process_run(self, run_id: str) -> None:
        db = SessionLocal()
        try:
            run = get_eval_run_by_id(db, run_id)
            if run is None:
                return
            if run.started_at is None:
                run.started_at = datetime.now()
            run.status = EvalRunStatus.PROCESSING
            db.commit()
            worker_count = normalize_eval_worker_count(run.worker_count)
        finally:
            db.close()

        prompt_runs_db = SessionLocal()
        try:
            prompt_run_ids = [
                item.prompt_run_id
                for item in list_eval_prompt_runs(prompt_runs_db, run_id)
                if item.status
                not in {
                    EvalPromptRunStatus.COMPLETED,
                    EvalPromptRunStatus.FAILED,
                }
            ]
        finally:
            prompt_runs_db.close()

        semaphore = asyncio.Semaphore(worker_count)

        async def _guarded_process(prompt_run_id: str) -> None:
            async with semaphore:
                try:
                    await self._process_prompt_run(run_id, prompt_run_id)
                except Exception as exc:
                    logger.exception(
                        "Eval prompt run failed unexpectedly "
                        "run_id=%s prompt_run_id=%s",
                        run_id,
                        prompt_run_id,
                    )
                    self._mark_prompt_run_failed(
                        prompt_run_id,
                        error_message=str(exc),
                    )

        await asyncio.gather(
            *[
                _guarded_process(prompt_run_id)
                for prompt_run_id in prompt_run_ids
            ],
            return_exceptions=False,
        )

        db = SessionLocal()
        try:
            run = get_eval_run_by_id(db, run_id)
            if run is not None:
                refresh_eval_run_state(db, run=run)
                try:
                    from evaluation.infringement.integration import score_run
                    score_run(db, run)
                except Exception as exc:
                    run.meta = {**(run.meta or {}), "scoring_error": str(exc)}
                    logger.exception("Research scoring failed")
                db.commit()
        finally:
            db.close()

    async def _process_prompt_run(
        self,
        run_id: str,
        prompt_run_id: str,
    ) -> None:
        db = SessionLocal()
        try:
            run = get_eval_run_by_id(db, run_id)
            prompt_run = (
                db.query(EvalPromptRun)
                .filter(EvalPromptRun.prompt_run_id == prompt_run_id)
                .first()
            )
            if run is None or prompt_run is None:
                return
            evaluation = get_eval_by_id(db, run.eval_id)
            if evaluation is None:
                raise ValueError("Eval definition could not be found")

            conversation_id = prompt_run.conversation_id
            request_id = prompt_run.request_id
            if not conversation_id or not request_id:
                conversation_id = str(uuid.uuid4())
                started_by_email = ""
                if isinstance(run.meta, dict):
                    value = run.meta.get("started_by_email")
                    if isinstance(value, str):
                        started_by_email = value
                llm_model = (
                    evaluation.meta.get("llm_model")
                    if isinstance(evaluation.meta, dict)
                    else None
                )
                effective_workspace_id = run.workspace_id or evaluation.workspace_id
                request_id = await message_queue_service.enqueue_message(
                    conversation_id=conversation_id,
                    user_message=prompt_run.prompt_text,
                    agent_id=evaluation.agent_id,
                    workspace_id=effective_workspace_id,
                    user_id=run.started_by or evaluation.created_by,
                    kind="eval",
                    autonomy=5,
                    llm_model=llm_model,
                    user_email=started_by_email,
                )
                await message_queue_service.maybe_generate_conversation_title(
                    conversation_id=conversation_id,
                    workspace_id=effective_workspace_id,
                    user_id=run.started_by or evaluation.created_by,
                    llm_model=llm_model,
                )
                prompt_run.conversation_id = conversation_id
                prompt_run.request_id = request_id

            prompt_run.status = EvalPromptRunStatus.PROCESSING
            prompt_run.started_at = prompt_run.started_at or datetime.now()
            prompt_run.meta = {
                **(prompt_run.meta or {}),
                "chat_url": f"#/chat/{conversation_id}",
            }
            refresh_eval_run_state(db, run=run)
            db.commit()
        finally:
            db.close()

        assert conversation_id is not None
        assert request_id is not None
        terminal_status, detail = await wait_for_prompt_request_completion(
            conversation_id=conversation_id,
            request_id=request_id,
        )

        db = SessionLocal()
        try:
            run = get_eval_run_by_id(db, run_id)
            prompt_run = (
                db.query(EvalPromptRun)
                .filter(EvalPromptRun.prompt_run_id == prompt_run_id)
                .first()
            )
            evaluation = (
                get_eval_by_id(db, run.eval_id)
                if run is not None
                else None
            )
            if run is None or prompt_run is None or evaluation is None:
                return

            if terminal_status == "completed":
                effective_workspace_id = run.workspace_id or evaluation.workspace_id
                messages = await message_queue_service.get_conversation_messages(
                    conversation_id=conversation_id,
                    workspace_id=effective_workspace_id,
                )
                final_response = await build_completed_final_response_from_messages(
                    conversation_id=conversation_id,
                    request_id=request_id,
                    messages=messages,
                )
                if final_response.status == "completed":
                    prompt_run.status = EvalPromptRunStatus.COMPLETED
                    prompt_run.final_output = final_response.content
                    prompt_run.error_message = None
                else:
                    prompt_run.status = EvalPromptRunStatus.FAILED
                    prompt_run.error_message = final_response.detail
            else:
                prompt_run.status = EvalPromptRunStatus.FAILED
                prompt_run.error_message = (
                    detail or f"Prompt run {terminal_status}"
                )

            prompt_run.completed_at = datetime.now()
            refresh_eval_run_state(db, run=run)
            db.commit()
        finally:
            db.close()

    def _mark_prompt_run_failed(
        self,
        prompt_run_id: str,
        *,
        error_message: str,
    ) -> None:
        db = SessionLocal()
        try:
            prompt_run = (
                db.query(EvalPromptRun)
                .filter(EvalPromptRun.prompt_run_id == prompt_run_id)
                .first()
            )
            if prompt_run is None:
                return
            prompt_run.status = EvalPromptRunStatus.FAILED
            prompt_run.error_message = error_message
            prompt_run.completed_at = datetime.now()
            run = get_eval_run_by_id(db, prompt_run.run_id)
            if run is not None:
                refresh_eval_run_state(
                    db,
                    run=run,
                    default_error_message=error_message,
                )
            db.commit()
        finally:
            db.close()


eval_service = EvalService()
