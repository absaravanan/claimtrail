import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from agents.registry import get_registered_agent
from cruds.db import (
    Skill,
    SkillAgentAssignment,
    SkillAssignmentType,
    SkillScopeType,
    get_db,
)
from endpoints.schemas import (
    PaginatedResponse,
    SkillAssignmentKind,
    SkillAssignmentRequest,
    SkillCreateRequest,
    SkillDefinition,
    SkillResponse,
    SkillScope,
    SkillUpdateRequest,
    SuccessResponse,
)
from services.skills import (
    get_skill_by_id,
    get_seeded_skill_template,
    refresh_skill_definition_cache,
    resolve_agent_skill_definitions,
    sync_skill_record,
    sync_seeded_skill_source_from_db,
    skill_content_hash,
    slugify_skill_name,
)
from services.knowledge_mirror import rebuild_knowledge_mirror
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    is_admin_email,
    require_permission,
)

router = APIRouter()


def _is_admin(user: APIAuthenticatedUser) -> bool:
    return bool(user.is_admin or is_admin_email(user.email))


def _validate_scope_payload(
    *,
    db: Session,
    scope_type: SkillScope,
    user_id: str | None,
    current_user: APIAuthenticatedUser,
) -> tuple[str | None, str | None]:
    if scope_type == SkillScope.GLOBAL:
        if not _is_admin(current_user):
            raise HTTPException(
                status_code=403,
                detail="Only administrators can manage global skills",
            )
        return None, None
    resolved_user_id = user_id or current_user.user_id
    if resolved_user_id != current_user.user_id and not _is_admin(current_user):
        raise HTTPException(
            status_code=403,
            detail="User scoped skills can only target the current authenticated user",
        )
    return None, resolved_user_id


def _ensure_can_mutate(
    *, skill: Skill, current_user: APIAuthenticatedUser
) -> None:
    """Raise 403 unless the user is admin or owns this user-scoped skill."""
    if _is_admin(current_user):
        return
    is_owner = (
        skill.scope_type == SkillScopeType.USER
        and skill.created_by == current_user.user_id
    )
    if not is_owner:
        raise HTTPException(
            status_code=403,
            detail="You can only modify your own skills",
        )


def _to_definition(skill: Skill, assignments: list[SkillAgentAssignment]) -> SkillDefinition:
    allow_agent_ids = sorted(
        row.agent_id
        for row in assignments
        if row.assignment_type == SkillAssignmentType.ALLOW
    )
    default_agent_ids = sorted(
        row.agent_id
        for row in assignments
        if row.assignment_type == SkillAssignmentType.DEFAULT_LOAD
    )
    return SkillDefinition(
        skill_id=skill.skill_id,
        name=skill.name,
        slug=skill.slug,
        summary=skill.summary,
        scope_type=SkillScope(skill.scope_type.value),
        user_id=skill.user_id,
        allowed_agent_ids=allow_agent_ids,
        default_agent_ids=default_agent_ids,
        updated_at=skill.updated_at,
        meta={
            **(skill.meta or {}),
            "content_hash": skill_content_hash(skill.content),
            "is_public": skill.is_public,
        },
    )


def _to_response(skill: Skill, assignments: list[SkillAgentAssignment]) -> SkillResponse:
    definition = _to_definition(skill, assignments)
    return SkillResponse(
        **definition.model_dump(),
        content=skill.content,
        is_active=skill.is_active,
        is_public=skill.is_public,
        created_by=skill.created_by,
        created_at=skill.created_at,
    )


def _assignment_rows(db: Session, skill_id: str) -> list[SkillAgentAssignment]:
    return (
        db.query(SkillAgentAssignment)
        .filter(SkillAgentAssignment.skill_id == skill_id)
        .all()
    )


@router.get("/admin/skills", response_model=PaginatedResponse[SkillResponse])
def list_admin_skills(
    page: int = 1,
    page_size: int = 20,
    scope_type: Optional[SkillScope] = None,
    is_active: Optional[bool] = None,
    current_user: APIAuthenticatedUser = Depends(require_permission("console", "manage_skills")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[SkillResponse]:
    """Admin endpoint: list all skills."""
    query = db.query(Skill)
    if is_active is not None:
        query = query.filter(Skill.is_active.is_(is_active))
    if scope_type is not None:
        query = query.filter(Skill.scope_type == SkillScopeType(scope_type.value))

    total = query.count()
    start = max(page - 1, 0) * page_size
    paged = (
        query.order_by(func.lower(Skill.name).asc(), Skill.updated_at.desc())
        .offset(start)
        .limit(page_size)
        .all()
    )
    data = [_to_response(skill, _assignment_rows(db, skill.skill_id)) for skill in paged]
    return PaginatedResponse.create(
        data=data,
        total_count=total,
        page=page,
        page_size=page_size,
        message="Admin skills retrieved successfully",
    )


@router.get("/skills", response_model=PaginatedResponse[SkillDefinition])
def list_skills(
    page: int = 1,
    page_size: int = 20,
    scope_type: Optional[SkillScope] = None,
    user_id: Optional[str] = None,
    agent_id: Optional[str] = None,
    is_active: Optional[bool] = True,
    include_defaults: bool = True,
    q: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(require_permission("skill", "read")),
) -> PaginatedResponse[SkillDefinition]:
    effective_user_id = user_id or current_user.user_id

    query = db.query(Skill)
    if is_active is not None:
        query = query.filter(Skill.is_active.is_(is_active))
    if scope_type is not None:
        query = query.filter(Skill.scope_type == SkillScopeType(scope_type.value))

    visibility_filters = []
    if include_defaults:
        visibility_filters.append(
            (Skill.scope_type == SkillScopeType.GLOBAL)
            & (Skill.is_public.is_(True))
        )
    visibility_filters.append(
        (Skill.scope_type == SkillScopeType.USER) & (Skill.user_id == effective_user_id)
    )
    if _is_admin(current_user):
        # Admins can see every skill, regardless of public flag or owner.
        visibility_filters.append(Skill.scope_type == SkillScopeType.GLOBAL)
    query = query.filter(or_(*visibility_filters))

    if q:
        normalized = f"%{q.strip()}%"
        query = query.filter(
            (Skill.name.ilike(normalized))
            | (Skill.slug.ilike(normalized))
            | (Skill.summary.ilike(normalized))
        )

    skills = query.order_by(Skill.updated_at.desc()).all()
    if agent_id:
        get_registered_agent(agent_id)
        definitions, _ = resolve_agent_skill_definitions(
            workspace_id=None,
            user_id=effective_user_id,
            agent_id=agent_id,
        )
        allowed_ids = {definition.skill_id for definition in definitions}
        skills = [skill for skill in skills if skill.skill_id in allowed_ids]

    total = len(skills)
    start = max(page - 1, 0) * page_size
    end = start + page_size
    paged = skills[start:end]
    data = [_to_definition(skill, _assignment_rows(db, skill.skill_id)) for skill in paged]
    return PaginatedResponse.create(
        data=data,
        total_count=total,
        page=page,
        page_size=page_size,
        message="Skills retrieved successfully",
    )


@router.post("/skills", response_model=SuccessResponse[SkillResponse])
def create_skill(
    data: SkillCreateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[SkillResponse]:
    _, resolved_user_id = _validate_scope_payload(
        db=db,
        scope_type=data.scope_type,
        user_id=data.user_id,
        current_user=current_user,
    )
    # Only admins can create public skills. User scoped skills stay private.
    is_public = bool(data.is_public) and _is_admin(current_user)
    skill = Skill(
        skill_id=str(uuid.uuid4()),
        name=data.name.strip(),
        slug=slugify_skill_name(data.slug or data.name),
        summary=data.summary.strip(),
        content=data.content,
        scope_type=SkillScopeType(data.scope_type.value),
        user_id=resolved_user_id,
        created_by=current_user.user_id,
        is_active=True,
        is_public=is_public,
        meta=data.meta,
    )
    db.add(skill)
    sync_seeded_skill_source_from_db(db, skill)
    db.commit()
    db.refresh(skill)
    refresh_skill_definition_cache(db)
    sync_skill_record(db, skill)
    return SuccessResponse.create(
        data=_to_response(skill, []),
        message="Skill created successfully",
    )


@router.get("/skills/{skill_id}", response_model=SuccessResponse[SkillResponse])
def get_skill(
    skill_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(require_permission("skill", "read")),
) -> SuccessResponse[SkillResponse]:
    skill = get_skill_by_id(db, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    if not _is_admin(current_user):
        is_owner = (
            skill.scope_type == SkillScopeType.USER
            and skill.created_by == current_user.user_id
        )
        is_public_default = (
            skill.scope_type == SkillScopeType.GLOBAL and skill.is_public
        )
        if not (is_owner or is_public_default):
            raise HTTPException(status_code=404, detail="Skill not found")
    return SuccessResponse.create(
        data=_to_response(skill, _assignment_rows(db, skill.skill_id)),
        message="Skill retrieved successfully",
    )


@router.put("/skills/{skill_id}", response_model=SuccessResponse[SkillResponse])
def update_skill(
    skill_id: str,
    data: SkillUpdateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[SkillResponse]:
    skill = get_skill_by_id(db, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    _ensure_can_mutate(skill=skill, current_user=current_user)

    updates = data.model_dump(exclude_unset=True)
    if "scope_type" in updates or "user_id" in updates:
        requested_scope = updates.get("scope_type", SkillScope(skill.scope_type.value))
        _, resolved_user_id = _validate_scope_payload(
            db=db,
            scope_type=requested_scope,
            user_id=updates.get("user_id", skill.user_id),
            current_user=current_user,
        )
        skill.scope_type = SkillScopeType(requested_scope.value)
        skill.user_id = resolved_user_id

    if "name" in updates and updates["name"] is not None:
        skill.name = updates["name"].strip()
    if "slug" in updates and updates["slug"] is not None:
        skill.slug = slugify_skill_name(updates["slug"])
    if "summary" in updates and updates["summary"] is not None:
        skill.summary = updates["summary"].strip()
    if "content" in updates and updates["content"] is not None:
        skill.content = updates["content"]
    if "is_public" in updates:
        # Only admins can flip the public flag.
        if _is_admin(current_user):
            skill.is_public = updates["is_public"]
    if "is_active" in updates:
        skill.is_active = updates["is_active"]
    if "meta" in updates and updates["meta"] is not None:
        if get_seeded_skill_template(skill.skill_id):
            skill.meta = {
                **(skill.meta or {}),
                **updates["meta"],
            }
        else:
            skill.meta = updates["meta"]

    sync_seeded_skill_source_from_db(db, skill)
    db.commit()
    db.refresh(skill)
    refresh_skill_definition_cache(db)
    sync_skill_record(db, skill)
    return SuccessResponse.create(
        data=_to_response(skill, _assignment_rows(db, skill.skill_id)),
        message="Skill updated successfully",
    )


@router.delete("/skills/{skill_id}", response_model=SuccessResponse[None])
def delete_skill(
    skill_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[None]:
    skill = get_skill_by_id(db, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    _ensure_can_mutate(skill=skill, current_user=current_user)
    skill.is_active = False
    sync_seeded_skill_source_from_db(db, skill)
    db.commit()
    refresh_skill_definition_cache(db)
    sync_skill_record(db, skill)
    return SuccessResponse.create(
        data=None,
        message="Skill deactivated successfully",
    )


def _upsert_assignment(
    *,
    db: Session,
    skill_id: str,
    agent_id: str,
    assignment_type: SkillAssignmentType,
    meta: dict,
) -> SkillAgentAssignment:
    row = (
        db.query(SkillAgentAssignment)
        .filter(
            SkillAgentAssignment.skill_id == skill_id,
            SkillAgentAssignment.agent_id == agent_id,
            SkillAgentAssignment.assignment_type == assignment_type,
        )
        .first()
    )
    if row is None:
        row = SkillAgentAssignment(
            skill_id=skill_id,
            agent_id=agent_id,
            assignment_type=assignment_type,
            meta=meta,
        )
        db.add(row)
    else:
        row.meta = meta
    db.flush()
    skill = get_skill_by_id(db, skill_id)
    if skill:
        sync_seeded_skill_source_from_db(db, skill)
    db.commit()
    db.refresh(row)
    refresh_skill_definition_cache(db)
    if skill:
        sync_skill_record(db, skill)
    return row


@router.get("/agents/{agent_id}/skills", response_model=SuccessResponse[dict])
def list_agent_skills(
    agent_id: str,
    user_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(require_permission("skill", "read")),
) -> SuccessResponse[dict]:
    get_registered_agent(agent_id)
    definitions, default_skill_ids = resolve_agent_skill_definitions(
        workspace_id=None,
        user_id=user_id or current_user.user_id,
        agent_id=agent_id,
    )
    return SuccessResponse.create(
        data={
            "agent_id": agent_id,
            "default_skill_ids": default_skill_ids,
            "skills": [definition.model_dump() for definition in definitions],
        },
        message="Agent skills retrieved successfully",
    )


@router.put("/agents/{agent_id}/skills/{skill_id}", response_model=SuccessResponse[dict])
def assign_default_skill(
    agent_id: str,
    skill_id: str,
    data: SkillAssignmentRequest,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(require_permission("skill", "update")),
) -> SuccessResponse[dict]:
    get_registered_agent(agent_id)
    skill = get_skill_by_id(db, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    _upsert_assignment(
        db=db,
        skill_id=skill_id,
        agent_id=agent_id,
        assignment_type=SkillAssignmentType.DEFAULT_LOAD,
        meta=data.meta,
    )
    return SuccessResponse.create(
        data={
            "agent_id": agent_id,
            "skill_id": skill_id,
            "assignment_type": SkillAssignmentKind.DEFAULT_LOAD,
        },
        message="Default skill assignment saved successfully",
    )


@router.put(
    "/agents/{agent_id}/skills/{skill_id}/allow",
    response_model=SuccessResponse[dict],
)
def allow_skill_for_agent(
    agent_id: str,
    skill_id: str,
    data: SkillAssignmentRequest,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(require_permission("skill", "update")),
) -> SuccessResponse[dict]:
    get_registered_agent(agent_id)
    skill = get_skill_by_id(db, skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")
    _upsert_assignment(
        db=db,
        skill_id=skill_id,
        agent_id=agent_id,
        assignment_type=SkillAssignmentType.ALLOW,
        meta=data.meta,
    )
    return SuccessResponse.create(
        data={
            "agent_id": agent_id,
            "skill_id": skill_id,
            "assignment_type": SkillAssignmentKind.ALLOW,
        },
        message="Agent allow rule saved successfully",
    )


@router.delete(
    "/agents/{agent_id}/skills/{skill_id}",
    response_model=SuccessResponse[None],
)
def delete_skill_assignments(
    agent_id: str,
    skill_id: str,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(require_permission("skill", "delete")),
) -> SuccessResponse[None]:
    get_registered_agent(agent_id)
    skill = get_skill_by_id(db, skill_id)
    (
        db.query(SkillAgentAssignment)
        .filter(
            SkillAgentAssignment.skill_id == skill_id,
            SkillAgentAssignment.agent_id == agent_id,
        )
        .delete(synchronize_session=False)
    )
    db.flush()
    if skill:
        sync_seeded_skill_source_from_db(db, skill)
    db.commit()
    refresh_skill_definition_cache(db)
    if skill:
        sync_skill_record(db, skill)
    return SuccessResponse.create(
        data=None,
        message="Skill assignments removed successfully",
    )


@router.post("/knowledge-mirror/rebuild", response_model=SuccessResponse[dict])
def rebuild_knowledge_mirror_endpoint(
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(require_permission("skill", "update")),
) -> SuccessResponse[dict]:
    result = rebuild_knowledge_mirror(db)
    refresh_skill_definition_cache(db)
    return SuccessResponse.create(
        data=result,
        message="Knowledge mirror rebuilt successfully",
    )
