"""Agent definition management endpoints.

Historically these lived under ``/admin/agents`` and were admin-only. They
are still registered at the same paths for backward compatibility, but are
now shared between admin and regular business-API users:

* Admins see and can mutate every agent definition.
* Non-admin users can read their own private agents plus any public
  admin-managed defaults (``is_public=True``), and they can freely create
  / update / delete agents they own. They cannot touch someone else's
  agent or flip the ``is_public`` flag.

This keeps a single code path for agent CRUD instead of duplicating the
endpoints under a separate ``/user-agents`` router.
"""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from cruds.db import (
    AgentDefinition as AgentRecord,
    AgentRuntimeKind,
    AgentToolAssignment,
    ToolCatalog,
    get_db,
)
from endpoints.schemas import (
    AgentCreateRequest,
    AgentDefinition,
    AgentResponse,
    AgentToolDefinition,
    AgentToolType,
    AgentUpdateRequest,
    AgentRuntimeKindValue,
    PaginatedResponse,
    SuccessResponse,
)
from services.agents import (
    get_cached_tool_catalog,
    get_seeded_agent_template,
    mark_agent_definition_cache_dirty,
    refresh_agent_definition_cache,
    slugify_agent_name,
    sync_code_tool_catalog,
    sync_seeded_agent_source_from_db,
)
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    is_admin_email,
)

router = APIRouter()


def _is_admin(user: APIAuthenticatedUser) -> bool:
    return bool(user.is_admin or is_admin_email(user.email))


def _ensure_can_mutate(
    *, agent: AgentRecord, current_user: APIAuthenticatedUser
) -> None:
    """Raise 403 unless the user is admin or owns this agent."""
    if _is_admin(current_user):
        return
    if agent.created_by != current_user.user_id:
        raise HTTPException(
            status_code=403,
            detail="You can only modify your own agents",
        )


def _ensure_can_read(
    *, agent: AgentRecord, current_user: APIAuthenticatedUser
) -> None:
    """Raise 404 unless the user is admin, owns the agent, or the agent is public."""
    if _is_admin(current_user):
        return
    if agent.created_by == current_user.user_id:
        return
    if agent.is_public:
        return
    raise HTTPException(status_code=404, detail="Agent not found")


def _tool_rows(db: Session, agent_id: str) -> list[AgentToolAssignment]:
    return (
        db.query(AgentToolAssignment)
        .filter(AgentToolAssignment.agent_id == agent_id)
        .all()
    )


def _to_definition(agent: AgentRecord, tool_rows: list[AgentToolAssignment]) -> AgentDefinition:
    return AgentDefinition(
        agent_id=agent.agent_id,
        name=agent.name,
        slug=agent.slug,
        description=agent.description,
        runtime_kind=AgentRuntimeKindValue(agent.runtime_kind.value),
        request_model_key=agent.request_model_key,
        message_name=agent.message_name,
        structured_response_key=agent.structured_response_key,
        structured_response_source_key=agent.structured_response_source_key,
        structured_response_default=agent.structured_response_default,
        allow_background_run=agent.allow_background_run,
        show_in_supervisor=agent.show_in_supervisor,
        is_active=agent.is_active,
        is_public=agent.is_public,
        tool_ids=sorted(row.tool_id for row in tool_rows),
        updated_at=agent.updated_at,
        meta=dict(agent.meta or {}),
    )


def _to_response(agent: AgentRecord, tool_rows: list[AgentToolAssignment]) -> AgentResponse:
    definition = _to_definition(agent, tool_rows)
    return AgentResponse(
        **definition.model_dump(),
        prompt=agent.prompt,
        created_by=agent.created_by,
        created_at=agent.created_at,
    )


def _get_agent(db: Session, agent_id: str) -> AgentRecord | None:
    return (
        db.query(AgentRecord)
        .filter(AgentRecord.agent_id == agent_id)
        .first()
    )


def _validate_tool_ids(db: Session, tool_ids: list[str]) -> list[str]:
    requested = [str(tool_id).strip() for tool_id in tool_ids if str(tool_id).strip()]
    requested = sorted(set(requested))
    if not requested:
        return []
    rows = (
        db.query(ToolCatalog)
        .filter(
            ToolCatalog.tool_id.in_(requested),
            ToolCatalog.is_active.is_(True),
        )
        .all()
    )
    found = {row.tool_id for row in rows}
    missing = [tool_id for tool_id in requested if tool_id not in found]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown or inactive tool_ids: {', '.join(missing)}",
        )
    return requested


def _sync_tool_assignments(
    db: Session, agent_id: str, tool_ids: list[str], *, source: str = "admin"
) -> None:
    current_rows = {row.tool_id: row for row in _tool_rows(db, agent_id)}
    desired = set(tool_ids)
    for tool_id, row in list(current_rows.items()):
        if tool_id not in desired:
            db.delete(row)
    for tool_id in sorted(desired):
        if tool_id in current_rows:
            continue
        db.add(
            AgentToolAssignment(
                agent_id=agent_id,
                tool_id=tool_id,
                meta={"source": source},
            )
        )
    db.flush()


@router.get("/admin/agent-tools", response_model=SuccessResponse[list[AgentToolDefinition]])
def list_agent_tools(
    _current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> SuccessResponse[list[AgentToolDefinition]]:
    sync_code_tool_catalog(db)
    db.commit()
    refresh_agent_definition_cache(db)
    return SuccessResponse.create(
        data=[
            AgentToolDefinition(
                tool_id=row.tool_id,
                name=row.name,
                description=row.description,
                tool_type=AgentToolType(row.tool_type),
                source_key=row.source_key,
                is_active=row.is_active,
                meta=row.meta,
                input_schema=row.input_schema,
                output_schema=row.output_schema,
                output_type=row.output_type,
                schema_source=row.schema_source,
            )
            for row in get_cached_tool_catalog()
        ],
        message="Agent tool catalog retrieved successfully",
    )


@router.get("/admin/agents", response_model=PaginatedResponse[AgentResponse])
def list_admin_agents(
    page: int = 1,
    page_size: int = 50,
    is_active: Optional[bool] = None,
    q: Optional[str] = Query(default=None),
    include_defaults: bool = Query(
        default=True,
        description=(
            "If true, non-admin users see their own agents plus public "
            "admin-managed defaults. Admins always see every agent."
        ),
    ),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AgentResponse]:
    query = db.query(AgentRecord)
    if not _is_admin(current_user):
        ownership_filter = AgentRecord.created_by == current_user.user_id
        if include_defaults:
            query = query.filter(
                (ownership_filter) | (AgentRecord.is_public.is_(True))
            )
        else:
            query = query.filter(ownership_filter)
    if is_active is not None:
        query = query.filter(AgentRecord.is_active.is_(is_active))
    if q:
        normalized = f"%{q.strip()}%"
        query = query.filter(
            (AgentRecord.name.ilike(normalized))
            | (AgentRecord.agent_id.ilike(normalized))
            | (AgentRecord.description.ilike(normalized))
        )
    total = query.count()
    start = max(page - 1, 0) * page_size
    rows = query.order_by(AgentRecord.updated_at.desc()).offset(start).limit(page_size).all()
    data = [_to_response(row, _tool_rows(db, row.agent_id)) for row in rows]
    return PaginatedResponse.create(
        data=data,
        total_count=total,
        page=page,
        page_size=page_size,
        message="Agents retrieved successfully",
    )


@router.get("/admin/agents/{agent_id}", response_model=SuccessResponse[AgentResponse])
def get_admin_agent(
    agent_id: str,
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> SuccessResponse[AgentResponse]:
    agent = _get_agent(db, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    _ensure_can_read(agent=agent, current_user=current_user)
    return SuccessResponse.create(
        data=_to_response(agent, _tool_rows(db, agent.agent_id)),
        message="Agent retrieved successfully",
    )


@router.post("/admin/agents", response_model=SuccessResponse[AgentResponse])
def create_admin_agent(
    data: AgentCreateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[AgentResponse]:
    tool_ids = _validate_tool_ids(db, data.tool_ids)
    agent_id = slugify_agent_name(data.slug or data.name).replace("-", "_")
    is_admin_user = _is_admin(current_user)
    # Non-admin users always get namespaced agent ids so they can never
    # collide with seeded/admin agents, even if two users pick the same name.
    if not is_admin_user:
        agent_id = f"user_{current_user.user_id}_{agent_id}".lower()
    while _get_agent(db, agent_id):
        agent_id = f"{agent_id}_{uuid.uuid4().hex[:6]}"
    # Only admins can create public agents; regular users' agents are private.
    is_public = bool(data.is_public) and is_admin_user
    agent = AgentRecord(
        agent_id=agent_id,
        name=data.name.strip(),
        slug=slugify_agent_name(data.slug or data.name),
        description=data.description.strip(),
        prompt=data.prompt,
        runtime_kind=AgentRuntimeKind(data.runtime_kind.value),
        request_model_key=data.request_model_key.strip() or "conversation",
        message_name=(data.message_name or agent_id).strip(),
        structured_response_key=data.structured_response_key,
        structured_response_source_key=data.structured_response_source_key,
        structured_response_default=data.structured_response_default,
        allow_background_run=data.allow_background_run,
        show_in_supervisor=data.show_in_supervisor,
        created_by=current_user.user_id,
        is_public=is_public,
        meta=data.meta,
    )
    db.add(agent)
    db.flush()
    _sync_tool_assignments(
        db,
        agent.agent_id,
        tool_ids,
        source="admin" if is_admin_user else "user",
    )
    sync_seeded_agent_source_from_db(db, agent)
    mark_agent_definition_cache_dirty(db, agent=agent)
    db.commit()
    db.refresh(agent)
    refresh_agent_definition_cache(db)
    return SuccessResponse.create(
        data=_to_response(agent, _tool_rows(db, agent.agent_id)),
        message="Agent created successfully",
    )


@router.put("/admin/agents/{agent_id}", response_model=SuccessResponse[AgentResponse])
def update_admin_agent(
    agent_id: str,
    data: AgentUpdateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[AgentResponse]:
    agent = _get_agent(db, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    _ensure_can_mutate(agent=agent, current_user=current_user)

    is_admin_user = _is_admin(current_user)
    updates = data.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        agent.name = updates["name"].strip()
    if "slug" in updates and updates["slug"] is not None:
        agent.slug = slugify_agent_name(updates["slug"])
    if "description" in updates and updates["description"] is not None:
        agent.description = updates["description"].strip()
    if "prompt" in updates and updates["prompt"] is not None:
        agent.prompt = updates["prompt"]
    if "runtime_kind" in updates and updates["runtime_kind"] is not None:
        agent.runtime_kind = AgentRuntimeKind(updates["runtime_kind"].value)
    if "request_model_key" in updates and updates["request_model_key"] is not None:
        agent.request_model_key = updates["request_model_key"].strip()
    if "message_name" in updates and updates["message_name"] is not None:
        agent.message_name = updates["message_name"].strip()
    if "structured_response_key" in updates:
        agent.structured_response_key = updates["structured_response_key"]
    if "structured_response_source_key" in updates:
        agent.structured_response_source_key = updates["structured_response_source_key"]
    if "structured_response_default" in updates:
        agent.structured_response_default = updates["structured_response_default"]
    if "allow_background_run" in updates:
        agent.allow_background_run = updates["allow_background_run"]
    if "show_in_supervisor" in updates:
        agent.show_in_supervisor = updates["show_in_supervisor"]
    if "is_public" in updates and is_admin_user:
        agent.is_public = updates["is_public"]
    if "is_active" in updates:
        agent.is_active = updates["is_active"]
    if "meta" in updates and updates["meta"] is not None:
        if get_seeded_agent_template(agent.agent_id):
            agent.meta = {**(agent.meta or {}), **updates["meta"]}
        else:
            agent.meta = updates["meta"]
    if "tool_ids" in updates and updates["tool_ids"] is not None:
        _sync_tool_assignments(
            db,
            agent.agent_id,
            _validate_tool_ids(db, updates["tool_ids"]),
            source="admin" if is_admin_user else "user",
        )

    sync_seeded_agent_source_from_db(db, agent)
    mark_agent_definition_cache_dirty(db, agent=agent)
    db.commit()
    db.refresh(agent)
    refresh_agent_definition_cache(db)
    return SuccessResponse.create(
        data=_to_response(agent, _tool_rows(db, agent.agent_id)),
        message="Agent updated successfully",
    )


@router.delete("/admin/agents/{agent_id}", response_model=SuccessResponse[None])
def delete_admin_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[None]:
    agent = _get_agent(db, agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")
    _ensure_can_mutate(agent=agent, current_user=current_user)
    agent.is_active = False
    sync_seeded_agent_source_from_db(db, agent)
    mark_agent_definition_cache_dirty(db, agent=agent)
    db.commit()
    refresh_agent_definition_cache(db)
    return SuccessResponse.create(
        data=None,
        message="Agent deactivated successfully",
    )
