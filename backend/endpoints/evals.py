from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from cruds.db import (
    EvalDefinition as EvalRecord,
    EvalPrompt,
    EvalPromptRun,
    EvalPromptRunStatus,
    EvalRun,
    EvalRunStatus,
    get_db,
)
from endpoints.schemas import (
    EvalCreateRequest,
    EvalDefinition,
    EvalPromptDefinition,
    EvalPromptRunDefinition,
    EvalPromptRunStatusValue,
    EvalResponse,
    EvalRunDefinition,
    EvalRunRequest,
    EvalRunStatusValue,
    EvalUpdateRequest,
    PaginatedResponse,
    SuccessResponse,
)
from services.agent_targets import validate_background_agent as validate_automation_agent
from services.evals import (
    create_eval_run,
    eval_service,
    get_eval_by_id,
    get_eval_run_by_id,
    list_eval_prompts,
    replace_eval_prompts,
)
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    require_permission,
)

router = APIRouter()


def _serialize_eval_prompt(prompt: EvalPrompt) -> EvalPromptDefinition:
    return EvalPromptDefinition(
        prompt_id=prompt.prompt_id,
        position=prompt.position,
        name=prompt.name,
        prompt_text=prompt.prompt_text,
        expected_output=(prompt.meta or {}).get("expected_output"),
        meta=dict(prompt.meta or {}),
    )


def _serialize_eval_definition(
    evaluation: EvalRecord,
    *,
    prompt_count: int,
) -> EvalDefinition:
    return EvalDefinition(
        eval_id=evaluation.eval_id,
        name=evaluation.name,
        description=evaluation.description,
        agent_id=evaluation.agent_id,
        created_by=evaluation.created_by,
        is_active=evaluation.is_active,
        prompt_count=prompt_count,
        updated_at=evaluation.updated_at,
        meta=dict(evaluation.meta or {}),
    )


def _serialize_eval_response(
    evaluation: EvalRecord,
    prompts: list[EvalPrompt],
) -> EvalResponse:
    return EvalResponse(
        **_serialize_eval_definition(
            evaluation,
            prompt_count=len(prompts),
        ).model_dump(),
        prompts=[_serialize_eval_prompt(prompt) for prompt in prompts],
        created_at=evaluation.created_at,
    )


def _serialize_eval_run(run: EvalRun) -> EvalRunDefinition:
    return EvalRunDefinition(
        run_id=run.run_id,
        eval_id=run.eval_id,
        started_by=run.started_by,
        agent_id=run.agent_id,
        status=EvalRunStatusValue(run.status.value),
        worker_count=run.worker_count,
        total_prompts=run.total_prompts,
        pending_prompt_count=run.pending_prompt_count,
        completed_prompt_count=run.completed_prompt_count,
        failed_prompt_count=run.failed_prompt_count,
        started_at=run.started_at,
        completed_at=run.completed_at,
        error_message=run.error_message,
        created_at=run.created_at,
        updated_at=run.updated_at,
        meta=dict(run.meta or {}),
    )


def _serialize_eval_prompt_run(prompt_run: EvalPromptRun) -> EvalPromptRunDefinition:
    return EvalPromptRunDefinition(
        prompt_run_id=prompt_run.prompt_run_id,
        run_id=prompt_run.run_id,
        prompt_id=prompt_run.prompt_id,
        conversation_id=prompt_run.conversation_id,
        request_id=prompt_run.request_id,
        position=prompt_run.position,
        prompt_name=prompt_run.prompt_name,
        prompt_text=prompt_run.prompt_text,
        expected_output=(prompt_run.meta or {}).get("expected_output"),
        status=EvalPromptRunStatusValue(prompt_run.status.value),
        final_output=prompt_run.final_output,
        error_message=prompt_run.error_message,
        started_at=prompt_run.started_at,
        completed_at=prompt_run.completed_at,
        created_at=prompt_run.created_at,
        updated_at=prompt_run.updated_at,
        meta=dict(prompt_run.meta or {}),
    )

def _require_eval_prompts(prompts: list[EvalPrompt]) -> None:
    if not prompts:
        raise HTTPException(status_code=400, detail="Eval must contain at least one prompt.")


def _resolve_eval_agent(agent_id: str) -> str:
    try:
        resolved_agent_id, _request_model_key = validate_automation_agent(agent_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return resolved_agent_id

def _ensure_run_visible(run: EvalRun, *, workspace_id: str | None) -> None:
    if workspace_id and run.workspace_id and run.workspace_id != workspace_id:
        raise HTTPException(status_code=403, detail="Cannot access this eval run.")


def _resolve_eval_workspace_id(
    workspace_id: str | None,
    current_user: APIAuthenticatedUser,
) -> str | None:
    if workspace_id:
        return workspace_id
    if current_user.is_admin:
        return None
    return workspace_id or str(current_user.user_id)


@router.get("/evals/agents")
def list_eval_agents(
    _current_user: APIAuthenticatedUser = Depends(require_permission("eval", "read")),
) -> dict:
    """Agents that can run unattended (used by the eval and schedule pickers)."""
    from services.agent_targets import list_background_agents

    return {"data": list_background_agents(), "message": "Eval-compatible agents retrieved successfully"}


@router.get(
    "/admin/evals",
    response_model=PaginatedResponse[EvalDefinition],
)
def list_admin_evals(
    page: int = 1,
    page_size: int = 20,
    workspace_id: Optional[str] = Query(default=None),
    is_active: Optional[bool] = True,
    q: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EvalDefinition]:
    query = db.query(EvalRecord)
    if is_active is not None:
        query = query.filter(EvalRecord.is_active.is_(is_active))
    if q:
        normalized = f"%{q.strip()}%"
        query = query.filter(
            (EvalRecord.name.ilike(normalized))
            | (EvalRecord.eval_id.ilike(normalized))
            | (EvalRecord.description.ilike(normalized))
            | (EvalRecord.agent_id.ilike(normalized))
        )
    if workspace_id:
        query = query.filter(EvalRecord.workspace_id == workspace_id)

    total = query.count()
    rows = (
        query.order_by(EvalRecord.updated_at.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    prompt_counts = {
        eval_id: count
        for eval_id, count in (
            db.query(EvalPrompt.eval_id, func.count(EvalPrompt.prompt_id))
            .filter(EvalPrompt.eval_id.in_([row.eval_id for row in rows]))
            .group_by(EvalPrompt.eval_id)
            .all()
            if rows
            else []
        )
    }
    return PaginatedResponse.create(
        data=[
            _serialize_eval_definition(row, prompt_count=prompt_counts.get(row.eval_id, 0))
            for row in rows
        ],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Evals retrieved successfully",
    )


@router.post(
    "/admin/evals",
    response_model=SuccessResponse[EvalResponse],
)
def create_eval(
    data: EvalCreateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[EvalResponse]:
    prompts_payload = [prompt for prompt in data.prompts if prompt.prompt_text.strip()]
    if not prompts_payload:
        raise HTTPException(status_code=400, detail="Eval must contain at least one prompt.")

    resolved_agent_id = _resolve_eval_agent(data.agent_id)
    evaluation = EvalRecord(
        eval_id=str(uuid.uuid4()),
        name=data.name.strip(),
        description=data.description.strip(),
        agent_id=resolved_agent_id,
        workspace_id=None,
        created_by=current_user.user_id,
        is_active=True,
        meta=dict(data.meta or {}),
    )
    db.add(evaluation)
    replace_eval_prompts(db, evaluation=evaluation, prompts=prompts_payload)
    db.commit()
    db.refresh(evaluation)
    prompts = list_eval_prompts(db, evaluation.eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval created successfully",
    )


@router.get(
    "/admin/evals/{eval_id}",
    response_model=SuccessResponse[EvalResponse],
)
def get_eval(
    eval_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[EvalResponse]:
    evaluation = get_eval_by_id(db, eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    prompts = list_eval_prompts(db, eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval retrieved successfully",
    )


@router.put(
    "/admin/evals/{eval_id}",
    response_model=SuccessResponse[EvalResponse],
)
def update_eval(
    eval_id: str,
    data: EvalUpdateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[EvalResponse]:
    evaluation = get_eval_by_id(db, eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    updates = data.model_dump(exclude_unset=True)
    if "agent_id" in updates and updates["agent_id"] is not None:
        evaluation.agent_id = _resolve_eval_agent(updates["agent_id"])
    if "workspace_id" in updates:
        evaluation.workspace_id = None
    if "name" in updates and updates["name"] is not None:
        evaluation.name = updates["name"].strip()
    if "description" in updates and updates["description"] is not None:
        evaluation.description = updates["description"].strip()
    if "is_active" in updates:
        evaluation.is_active = bool(updates["is_active"])
    if "meta" in updates and updates["meta"] is not None:
        evaluation.meta = dict(updates["meta"])
    evaluation.workspace_id = None
    if "prompts" in updates and updates["prompts"] is not None:
        prompts_payload = [
            prompt for prompt in data.prompts or [] if prompt.prompt_text.strip()
        ]
        if not prompts_payload:
            raise HTTPException(
                status_code=400,
                detail="Eval must contain at least one prompt.",
            )
        replace_eval_prompts(db, evaluation=evaluation, prompts=prompts_payload)

    db.commit()
    db.refresh(evaluation)
    prompts = list_eval_prompts(db, eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval updated successfully",
    )


@router.delete(
    "/admin/evals/{eval_id}",
    response_model=SuccessResponse[None],
)
def delete_eval(
    eval_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[None]:
    evaluation = get_eval_by_id(db, eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    evaluation.is_active = False
    db.commit()
    return SuccessResponse.create(
        data=None,
        message="Eval deactivated successfully",
    )


@router.get(
    "/admin/evals/{eval_id}/runs",
    response_model=PaginatedResponse[EvalRunDefinition],
)
def list_eval_runs(
    eval_id: str,
    page: int = 1,
    page_size: int = 20,
    status: Optional[EvalRunStatusValue] = None,
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> PaginatedResponse[EvalRunDefinition]:
    evaluation = get_eval_by_id(db, eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    effective_workspace_id = _resolve_eval_workspace_id(workspace_id, current_user)
    query = db.query(EvalRun).filter(EvalRun.eval_id == eval_id)
    if effective_workspace_id is not None:
        query = query.filter(EvalRun.workspace_id == effective_workspace_id)
    if status is not None:
        query = query.filter(EvalRun.status == EvalRunStatus(status.value))
    total = query.count()
    rows = (
        query.order_by(EvalRun.created_at.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedResponse.create(
        data=[_serialize_eval_run(row) for row in rows],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Eval runs retrieved successfully",
    )


@router.post(
    "/admin/evals/{eval_id}/runs",
    response_model=SuccessResponse[EvalRunDefinition],
)
async def run_eval(
    eval_id: str,
    data: EvalRunRequest,
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[EvalRunDefinition]:
    evaluation = get_eval_by_id(db, eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    prompts = list_eval_prompts(db, eval_id)
    _require_eval_prompts(prompts)
    run = create_eval_run(
        db,
        evaluation=evaluation,
        workspace_id=workspace_id or str(current_user.user_id),
        prompts=prompts,
        worker_count=data.worker_count,
        started_by=current_user.user_id,
        started_by_email=current_user.email,
    )
    db.commit()
    db.refresh(run)
    await eval_service.kickoff_run(run.run_id)
    return SuccessResponse.create(
        data=_serialize_eval_run(run),
        message="Eval run queued successfully",
    )


@router.get(
    "/admin/eval-runs/{run_id}",
    response_model=SuccessResponse[EvalRunDefinition],
)
def get_eval_run(
    run_id: str,
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> SuccessResponse[EvalRunDefinition]:
    run = get_eval_run_by_id(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found")
    evaluation = get_eval_by_id(db, run.eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    _ensure_run_visible(
        run,
        workspace_id=_resolve_eval_workspace_id(workspace_id, current_user),
    )
    return SuccessResponse.create(
        data=_serialize_eval_run(run),
        message="Eval run retrieved successfully",
    )


@router.get(
    "/admin/eval-runs/{run_id}/prompt-runs",
    response_model=PaginatedResponse[EvalPromptRunDefinition],
)
def get_eval_prompt_runs(
    run_id: str,
    page: int = 1,
    page_size: int = 50,
    status: Optional[EvalPromptRunStatusValue] = None,
    db: Session = Depends(get_db),
    workspace_id: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_evals")
    ),
) -> PaginatedResponse[EvalPromptRunDefinition]:
    run = get_eval_run_by_id(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found")
    evaluation = get_eval_by_id(db, run.eval_id)
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    _ensure_run_visible(
        run,
        workspace_id=_resolve_eval_workspace_id(workspace_id, current_user),
    )
    query = db.query(EvalPromptRun).filter(EvalPromptRun.run_id == run_id)
    if status is not None:
        query = query.filter(
            EvalPromptRun.status == EvalPromptRunStatus(status.value)
        )
    total = query.count()
    rows = (
        query.order_by(EvalPromptRun.position.asc(), EvalPromptRun.created_at.asc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedResponse.create(
        data=[_serialize_eval_prompt_run(row) for row in rows],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Eval prompt runs retrieved successfully",
    )


# ---------------------------------------------------------------------------
# User-scoped evals
#
# Each authenticated user can manage their own private set of evals. These
# endpoints filter strictly by `created_by == current_user.user_id` so a user
# can never see, mutate, or trigger an eval that belongs to someone else.
# Admin-managed evals (created via the /admin/evals endpoints with no
# created_by tied to a regular user) remain isolated as well.
# ---------------------------------------------------------------------------


def _user_eval_query(db: Session, user: APIAuthenticatedUser):
    return db.query(EvalRecord).filter(EvalRecord.created_by == user.user_id)


def _get_user_eval_or_404(
    db: Session,
    eval_id: str,
    user: APIAuthenticatedUser,
) -> EvalRecord:
    evaluation = (
        _user_eval_query(db, user)
        .filter(EvalRecord.eval_id == eval_id)
        .first()
    )
    if evaluation is None:
        raise HTTPException(status_code=404, detail="Eval not found")
    return evaluation


def _get_user_eval_run_or_404(
    db: Session,
    run_id: str,
    user: APIAuthenticatedUser,
) -> tuple[EvalRun, EvalRecord]:
    run = get_eval_run_by_id(db, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Eval run not found")
    evaluation = get_eval_by_id(db, run.eval_id)
    if evaluation is None or evaluation.created_by != user.user_id:
        raise HTTPException(status_code=404, detail="Eval run not found")
    return run, evaluation


@router.get(
    "/evals",
    response_model=PaginatedResponse[EvalDefinition],
)
def list_user_evals(
    page: int = 1,
    page_size: int = 20,
    is_active: Optional[bool] = True,
    q: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EvalDefinition]:
    query = _user_eval_query(db, current_user)
    if is_active is not None:
        query = query.filter(EvalRecord.is_active.is_(is_active))
    if q:
        normalized = f"%{q.strip()}%"
        query = query.filter(
            (EvalRecord.name.ilike(normalized))
            | (EvalRecord.eval_id.ilike(normalized))
            | (EvalRecord.description.ilike(normalized))
            | (EvalRecord.agent_id.ilike(normalized))
        )

    total = query.count()
    rows = (
        query.order_by(EvalRecord.updated_at.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    prompt_counts = {
        eval_id: count
        for eval_id, count in (
            db.query(EvalPrompt.eval_id, func.count(EvalPrompt.prompt_id))
            .filter(EvalPrompt.eval_id.in_([row.eval_id for row in rows]))
            .group_by(EvalPrompt.eval_id)
            .all()
            if rows
            else []
        )
    }
    return PaginatedResponse.create(
        data=[
            _serialize_eval_definition(row, prompt_count=prompt_counts.get(row.eval_id, 0))
            for row in rows
        ],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Evals retrieved successfully",
    )


@router.post(
    "/evals",
    response_model=SuccessResponse[EvalResponse],
)
def create_user_eval(
    data: EvalCreateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[EvalResponse]:
    prompts_payload = [prompt for prompt in data.prompts if prompt.prompt_text.strip()]
    if not prompts_payload:
        raise HTTPException(status_code=400, detail="Eval must contain at least one prompt.")

    resolved_agent_id = _resolve_eval_agent(data.agent_id)
    evaluation = EvalRecord(
        eval_id=str(uuid.uuid4()),
        name=data.name.strip(),
        description=data.description.strip(),
        agent_id=resolved_agent_id,
        workspace_id=None,
        created_by=current_user.user_id,
        is_active=True,
        meta=dict(data.meta or {}),
    )
    db.add(evaluation)
    replace_eval_prompts(db, evaluation=evaluation, prompts=prompts_payload)
    db.commit()
    db.refresh(evaluation)
    prompts = list_eval_prompts(db, evaluation.eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval created successfully",
    )


@router.get(
    "/evals/{eval_id}",
    response_model=SuccessResponse[EvalResponse],
)
def get_user_eval(
    eval_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[EvalResponse]:
    evaluation = _get_user_eval_or_404(db, eval_id, current_user)
    prompts = list_eval_prompts(db, eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval retrieved successfully",
    )


@router.put(
    "/evals/{eval_id}",
    response_model=SuccessResponse[EvalResponse],
)
def update_user_eval(
    eval_id: str,
    data: EvalUpdateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[EvalResponse]:
    evaluation = _get_user_eval_or_404(db, eval_id, current_user)
    updates = data.model_dump(exclude_unset=True)
    if "agent_id" in updates and updates["agent_id"] is not None:
        evaluation.agent_id = _resolve_eval_agent(updates["agent_id"])
    if "name" in updates and updates["name"] is not None:
        evaluation.name = updates["name"].strip()
    if "description" in updates and updates["description"] is not None:
        evaluation.description = updates["description"].strip()
    if "is_active" in updates:
        evaluation.is_active = bool(updates["is_active"])
    if "meta" in updates and updates["meta"] is not None:
        evaluation.meta = dict(updates["meta"])
    evaluation.workspace_id = None
    if "prompts" in updates and updates["prompts"] is not None:
        prompts_payload = [
            prompt for prompt in data.prompts or [] if prompt.prompt_text.strip()
        ]
        if not prompts_payload:
            raise HTTPException(
                status_code=400,
                detail="Eval must contain at least one prompt.",
            )
        replace_eval_prompts(db, evaluation=evaluation, prompts=prompts_payload)

    db.commit()
    db.refresh(evaluation)
    prompts = list_eval_prompts(db, eval_id)
    return SuccessResponse.create(
        data=_serialize_eval_response(evaluation, prompts),
        message="Eval updated successfully",
    )


@router.delete(
    "/evals/{eval_id}",
    response_model=SuccessResponse[None],
)
def delete_user_eval(
    eval_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[None]:
    evaluation = _get_user_eval_or_404(db, eval_id, current_user)
    evaluation.is_active = False
    db.commit()
    return SuccessResponse.create(
        data=None,
        message="Eval deactivated successfully",
    )


@router.get(
    "/evals/{eval_id}/runs",
    response_model=PaginatedResponse[EvalRunDefinition],
)
def list_user_eval_runs(
    eval_id: str,
    page: int = 1,
    page_size: int = 20,
    status: Optional[EvalRunStatusValue] = None,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> PaginatedResponse[EvalRunDefinition]:
    _get_user_eval_or_404(db, eval_id, current_user)
    query = (
        db.query(EvalRun)
        .filter(EvalRun.eval_id == eval_id)
        .filter(EvalRun.started_by == current_user.user_id)
    )
    if status is not None:
        query = query.filter(EvalRun.status == EvalRunStatus(status.value))
    total = query.count()
    rows = (
        query.order_by(EvalRun.created_at.desc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedResponse.create(
        data=[_serialize_eval_run(row) for row in rows],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Eval runs retrieved successfully",
    )


@router.post(
    "/evals/{eval_id}/runs",
    response_model=SuccessResponse[EvalRunDefinition],
)
async def run_user_eval(
    eval_id: str,
    data: EvalRunRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[EvalRunDefinition]:
    evaluation = _get_user_eval_or_404(db, eval_id, current_user)
    prompts = list_eval_prompts(db, eval_id)
    _require_eval_prompts(prompts)
    run = create_eval_run(
        db,
        evaluation=evaluation,
        workspace_id=str(current_user.user_id),
        prompts=prompts,
        worker_count=data.worker_count,
        started_by=current_user.user_id,
        started_by_email=current_user.email,
    )
    db.commit()
    db.refresh(run)
    await eval_service.kickoff_run(run.run_id)
    return SuccessResponse.create(
        data=_serialize_eval_run(run),
        message="Eval run queued successfully",
    )


@router.get(
    "/eval-runs/{run_id}",
    response_model=SuccessResponse[EvalRunDefinition],
)
def get_user_eval_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[EvalRunDefinition]:
    run, _ = _get_user_eval_run_or_404(db, run_id, current_user)
    if run.started_by and run.started_by != current_user.user_id:
        raise HTTPException(status_code=404, detail="Eval run not found")
    return SuccessResponse.create(
        data=_serialize_eval_run(run),
        message="Eval run retrieved successfully",
    )


@router.get(
    "/eval-runs/{run_id}/prompt-runs",
    response_model=PaginatedResponse[EvalPromptRunDefinition],
)
def list_user_eval_prompt_runs(
    run_id: str,
    page: int = 1,
    page_size: int = 50,
    status: Optional[EvalPromptRunStatusValue] = None,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> PaginatedResponse[EvalPromptRunDefinition]:
    run, _ = _get_user_eval_run_or_404(db, run_id, current_user)
    if run.started_by and run.started_by != current_user.user_id:
        raise HTTPException(status_code=404, detail="Eval run not found")
    query = db.query(EvalPromptRun).filter(EvalPromptRun.run_id == run_id)
    if status is not None:
        query = query.filter(
            EvalPromptRun.status == EvalPromptRunStatus(status.value)
        )
    total = query.count()
    rows = (
        query.order_by(EvalPromptRun.position.asc(), EvalPromptRun.created_at.asc())
        .offset(max(page - 1, 0) * page_size)
        .limit(page_size)
        .all()
    )
    return PaginatedResponse.create(
        data=[_serialize_eval_prompt_run(row) for row in rows],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Eval prompt runs retrieved successfully",
    )
