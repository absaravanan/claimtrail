from __future__ import annotations

import asyncio
import logging
import uuid
import os
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import or_

from cruds.db import AgentJob, AgentJobStatus, SessionLocal
from services.agent_invocation import invoke_registered_agent
from services.agent_triggers import TriggerEvent, resolve_trigger_targets

logger = logging.getLogger(__name__)

# P2 job runtime defaults for the legacy agent_jobs table.
AGENT_JOB_MAX_ATTEMPTS = int(os.getenv("AGENT_JOB_MAX_ATTEMPTS", "3"))
AGENT_JOB_TIMEOUT_S = float(os.getenv("AGENT_JOB_TIMEOUT_S", "1800"))
AGENT_JOB_BACKOFF_BASE_S = float(os.getenv("AGENT_JOB_BACKOFF_BASE_S", "30"))


def enqueue_agent_job(
    *,
    agent_id: str,
    request_payload: dict[str, Any],
    trigger_type: str,
    trigger_ref: str | None,
    scheduled_for: datetime | None = None,
    meta: dict[str, Any] | None = None,
) -> str:
    db = SessionLocal()
    try:
        job = None
        if trigger_ref:
            job = (
                db.query(AgentJob)
                .filter(
                    AgentJob.agent_id == agent_id,
                    AgentJob.trigger_type == trigger_type,
                    AgentJob.trigger_ref == trigger_ref,
                )
                .first()
            )
        if job is None:
            job = AgentJob(
                job_id=str(uuid.uuid4()),
                agent_id=agent_id,
                trigger_type=trigger_type,
                trigger_ref=trigger_ref,
                job_type="agent_invoke",
            )
            db.add(job)
        if job.status != AgentJobStatus.COMPLETED:
            job.status = AgentJobStatus.PENDING
        job.request_payload = request_payload
        job.scheduled_for = scheduled_for
        job.error_message = None
        job.meta = {**(job.meta or {}), **(meta or {})}
        db.commit()
        return job.job_id
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def dispatch_trigger_event(event: TriggerEvent) -> list[str]:
    job_ids: list[str] = []
    for target, payload, meta in resolve_trigger_targets(event):
        job_ids.append(
            enqueue_agent_job(
                agent_id=target.agent_id,
                request_payload=payload,
                trigger_type=event.trigger_type,
                trigger_ref=event.trigger_ref,
                meta=meta,
            )
        )
    return job_ids


class AgentJobService:
    def __init__(self):
        self._processing = False
        self._task: asyncio.Task | None = None

    async def start(self):
        if not self._processing:
            self._processing = True
            self._task = asyncio.create_task(self._process_queue())
            logger.info("Agent job processor started")

    async def stop(self):
        if self._processing:
            self._processing = False
            if self._task:
                self._task.cancel()
                try:
                    await asyncio.wait_for(self._task, timeout=5.0)
                except asyncio.CancelledError:
                    logger.info("Agent job processor task cancelled")
                except asyncio.TimeoutError:
                    logger.warning(
                        "Agent job processor did not stop within timeout"
                    )
            logger.info("Agent job processor stopped")

    async def _process_queue(self):
        while self._processing:
            try:
                await self._process_pending_jobs()
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                logger.info("Agent job processor cancelled")
                break
            except Exception as exc:
                logger.error(
                    "Error in agent job processor: %s",
                    exc,
                    exc_info=True,
                )
                await asyncio.sleep(5)

    async def _process_pending_jobs(self):
        db = SessionLocal()
        job_rows: list[dict[str, Any]] = []
        try:
            rows = (
                db.query(AgentJob)
                .filter(
                    AgentJob.status == AgentJobStatus.PENDING,
                    or_(
                        AgentJob.scheduled_for.is_(None),
                        AgentJob.scheduled_for <= datetime.now(),
                    ),
                )
                .order_by(AgentJob.created_at)
                .limit(10)
                .with_for_update(skip_locked=True)
                .all()
            )
            if not rows:
                return
            for row in rows:
                row.status = AgentJobStatus.PROCESSING
                row.attempts_count = (row.attempts_count or 0) + 1
                row.updated_at = datetime.now()
                job_rows.append(
                    {
                        "job_id": row.job_id,
                        "agent_id": row.agent_id,
                        "request_payload": row.request_payload or {},
                        "meta": row.meta or {},
                        "attempts_count": row.attempts_count or 1,
                    }
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        for row in job_rows:
            await self._process_single_job(row)

    async def _process_single_job(self, job_data: dict[str, Any]):
        try:
            is_automation_job = bool(
                (job_data.get("meta") or {}).get("automation_id")
                or (job_data.get("meta") or {}).get("automation_run_id")
            )
            result = await asyncio.wait_for(
                invoke_registered_agent(
                    job_data["agent_id"],
                    job_data["request_payload"],
                    background=True,
                    allow_background_override=is_automation_job,
                ),
                timeout=AGENT_JOB_TIMEOUT_S,
            )
            db = SessionLocal()
            try:
                db.query(AgentJob).filter(
                    AgentJob.job_id == job_data["job_id"]
                ).update(
                    {
                        "status": AgentJobStatus.COMPLETED,
                        "processed_at": datetime.now(),
                        "error_message": None,
                        "updated_at": datetime.now(),
                        "result_payload": {
                            "agent_id": result.agent_id,
                            "messages": result.messages,
                        },
                    }
                )
                db.commit()
            finally:
                db.close()
        except Exception as exc:
            logger.error(
                "Failed to process agent job %s: %s",
                job_data["job_id"],
                exc,
                exc_info=True,
            )
            self._record_failure(job_data, exc)

    @staticmethod
    def _record_failure(job_data: dict[str, Any], exc: BaseException) -> None:
        """Retry with exponential backoff; after the last attempt, dead-letter."""
        from services.jobs.policy import JobPolicy, backoff_seconds

        attempts = int(job_data.get("attempts_count") or 1)
        error = str(exc) or type(exc).__name__
        if isinstance(exc, asyncio.TimeoutError):
            error = f"Timed out after {AGENT_JOB_TIMEOUT_S:.0f}s"
        retry = attempts < AGENT_JOB_MAX_ATTEMPTS
        db = SessionLocal()
        try:
            values: dict[str, Any] = {"error_message": error, "updated_at": datetime.now()}
            if retry:
                delay = backoff_seconds(
                    JobPolicy(backoff_base_s=AGENT_JOB_BACKOFF_BASE_S), attempts - 1
                )
                values["status"] = AgentJobStatus.PENDING
                values["scheduled_for"] = datetime.now() + timedelta(seconds=delay)
            else:
                values["status"] = AgentJobStatus.FAILED
                values["meta"] = {**(job_data.get("meta") or {}), "dead_lettered": True}
            db.query(AgentJob).filter(AgentJob.job_id == job_data["job_id"]).update(values)
            db.commit()
        finally:
            db.close()
        if not retry:
            try:
                from services.jobs.runtime import record_dead_letter

                record_dead_letter(
                    source_kind="job",
                    source_ref=f"agent_job:{job_data['agent_id']}",
                    external_id=job_data["job_id"],
                    payload={"job_id": job_data["job_id"], "agent_id": job_data["agent_id"], "meta": job_data.get("meta")},
                    error=error,
                    attempts=attempts,
                )
            except Exception:
                logger.exception("Could not record dead letter for agent job %s", job_data["job_id"])


agent_job_service = AgentJobService()
