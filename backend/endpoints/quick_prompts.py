import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from cruds.db import QuickPrompt, QuickPromptScopeType, get_db
from endpoints.schemas import (
    PaginatedResponse,
    QuickPromptCreateRequest,
    QuickPromptResponse,
    QuickPromptScope,
    QuickPromptUpdateRequest,
    SuccessResponse,
)
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    require_permission,
)

router = APIRouter()


def _show_in_empty_chat(prompt: QuickPrompt) -> bool:
    return bool((prompt.meta or {}).get("show_in_empty_chat", True))


def _merge_meta(
    existing_meta: dict | None,
    incoming_meta: dict | None,
    *,
    show_in_empty_chat: bool | None = None,
) -> dict:
    meta = dict(existing_meta or {})
    if incoming_meta is not None:
        meta.update(incoming_meta)
    if show_in_empty_chat is not None:
        meta["show_in_empty_chat"] = show_in_empty_chat
    elif "show_in_empty_chat" not in meta:
        meta["show_in_empty_chat"] = True
    return meta


def _serialize(prompt: QuickPrompt) -> QuickPromptResponse:
    return QuickPromptResponse(
        quick_prompt_id=prompt.quick_prompt_id,
        title=prompt.title,
        text=prompt.text,
        icon=prompt.icon,
        scope_type=QuickPromptScope(prompt.scope_type.value),
        user_id=prompt.user_id,
        sort_order=prompt.sort_order,
        is_active=prompt.is_active,
        show_in_empty_chat=_show_in_empty_chat(prompt),
        created_at=prompt.created_at,
        updated_at=prompt.updated_at,
        meta=prompt.meta or {},
    )


def _sorted_prompts(prompts: list[QuickPrompt]) -> list[QuickPrompt]:
    return sorted(
        prompts,
        key=lambda prompt: (
            -(prompt.created_at or datetime(1970, 1, 1)).timestamp(),
            -prompt.sort_order,
            0 if prompt.scope_type == QuickPromptScopeType.GLOBAL else 1,
            prompt.title.lower(),
        ),
    )


def _find_prompt(
    db: Session,
    quick_prompt_id: str,
    *,
    scope_type: QuickPromptScopeType | None = None,
) -> QuickPrompt | None:
    prompts = db.query(QuickPrompt).all()
    for prompt in prompts:
        if prompt.quick_prompt_id != quick_prompt_id:
            continue
        if scope_type is not None and prompt.scope_type != scope_type:
            continue
        return prompt
    return None


@router.get(
    "/quick-prompts",
    response_model=PaginatedResponse[QuickPromptResponse],
)
def list_quick_prompts(
    page: int = 1,
    page_size: int = 50,
    is_active: Optional[bool] = True,
    empty_chat_only: bool = False,
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[QuickPromptResponse]:
    prompts = [
        prompt
        for prompt in db.query(QuickPrompt).all()
        if (
            prompt.scope_type == QuickPromptScopeType.GLOBAL
            or (
                prompt.scope_type == QuickPromptScopeType.USER
                and prompt.user_id == current_user.user_id
            )
        )
        and (is_active is None or prompt.is_active is is_active)
        and (not empty_chat_only or _show_in_empty_chat(prompt))
    ]
    prompts = _sorted_prompts(prompts)
    total = len(prompts)
    start = max(page - 1, 0) * page_size
    end = start + page_size
    return PaginatedResponse.create(
        data=[_serialize(prompt) for prompt in prompts[start:end]],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Quick prompts retrieved successfully",
    )


@router.post(
    "/quick-prompts",
    response_model=SuccessResponse[QuickPromptResponse],
)
def create_quick_prompt(
    data: QuickPromptCreateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[QuickPromptResponse]:
    prompt = QuickPrompt(
        quick_prompt_id=str(uuid.uuid4()),
        title=data.title.strip(),
        text=data.text.strip(),
        icon=data.icon,
        scope_type=QuickPromptScopeType.USER,
        user_id=current_user.user_id,
        sort_order=data.sort_order,
        is_active=True,
        meta=_merge_meta(
            data.meta,
            None,
            show_in_empty_chat=data.show_in_empty_chat,
        ),
    )
    db.add(prompt)
    db.commit()
    db.refresh(prompt)
    return SuccessResponse.create(
        data=_serialize(prompt),
        message="Quick prompt created successfully",
    )


@router.put(
    "/quick-prompts/{quick_prompt_id}",
    response_model=SuccessResponse[QuickPromptResponse],
)
def update_quick_prompt(
    quick_prompt_id: str,
    data: QuickPromptUpdateRequest,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[QuickPromptResponse]:
    prompt = _find_prompt(
        db,
        quick_prompt_id,
        scope_type=QuickPromptScopeType.USER,
    )
    if prompt is None or prompt.user_id != current_user.user_id:
        raise HTTPException(status_code=404, detail="Quick prompt not found")

    updates = data.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is not None:
        prompt.title = updates["title"].strip()
    if "text" in updates and updates["text"] is not None:
        prompt.text = updates["text"].strip()
    if "icon" in updates:
        prompt.icon = updates["icon"]
    if "sort_order" in updates and updates["sort_order"] is not None:
        prompt.sort_order = updates["sort_order"]
    if "is_active" in updates:
        prompt.is_active = updates["is_active"]
    if "meta" in updates or "show_in_empty_chat" in updates:
        prompt.meta = _merge_meta(
            prompt.meta,
            updates.get("meta"),
            show_in_empty_chat=updates.get("show_in_empty_chat"),
        )

    db.commit()
    db.refresh(prompt)
    return SuccessResponse.create(
        data=_serialize(prompt),
        message="Quick prompt updated successfully",
    )


@router.delete(
    "/quick-prompts/{quick_prompt_id}",
    response_model=SuccessResponse[None],
)
def delete_quick_prompt(
    quick_prompt_id: str,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[None]:
    prompt = _find_prompt(
        db,
        quick_prompt_id,
        scope_type=QuickPromptScopeType.USER,
    )
    if prompt is None or prompt.user_id != current_user.user_id:
        raise HTTPException(status_code=404, detail="Quick prompt not found")
    prompt.is_active = False
    db.commit()
    return SuccessResponse.create(
        data=None,
        message="Quick prompt deleted successfully",
    )


@router.get(
    "/admin/quick-prompts",
    response_model=PaginatedResponse[QuickPromptResponse],
)
def list_admin_quick_prompts(
    page: int = 1,
    page_size: int = 50,
    is_active: Optional[bool] = None,
    _current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_skills")
    ),
    db: Session = Depends(get_db),
) -> PaginatedResponse[QuickPromptResponse]:
    prompts = [
        prompt
        for prompt in db.query(QuickPrompt).all()
        if prompt.scope_type == QuickPromptScopeType.GLOBAL
        and (is_active is None or prompt.is_active is is_active)
    ]
    prompts = _sorted_prompts(prompts)
    total = len(prompts)
    start = max(page - 1, 0) * page_size
    end = start + page_size
    return PaginatedResponse.create(
        data=[_serialize(prompt) for prompt in prompts[start:end]],
        total_count=total,
        page=page,
        page_size=page_size,
        message="Admin quick prompts retrieved successfully",
    )


@router.post(
    "/admin/quick-prompts",
    response_model=SuccessResponse[QuickPromptResponse],
)
def create_admin_quick_prompt(
    data: QuickPromptCreateRequest,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_skills")
    ),
) -> SuccessResponse[QuickPromptResponse]:
    prompt = QuickPrompt(
        quick_prompt_id=str(uuid.uuid4()),
        title=data.title.strip(),
        text=data.text.strip(),
        icon=data.icon,
        scope_type=QuickPromptScopeType.GLOBAL,
        user_id=None,
        sort_order=data.sort_order,
        is_active=True,
        meta=_merge_meta(
            data.meta,
            None,
            show_in_empty_chat=data.show_in_empty_chat,
        ),
    )
    db.add(prompt)
    db.commit()
    db.refresh(prompt)
    return SuccessResponse.create(
        data=_serialize(prompt),
        message="Global quick prompt created successfully",
    )


@router.put(
    "/admin/quick-prompts/{quick_prompt_id}",
    response_model=SuccessResponse[QuickPromptResponse],
)
def update_admin_quick_prompt(
    quick_prompt_id: str,
    data: QuickPromptUpdateRequest,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_skills")
    ),
) -> SuccessResponse[QuickPromptResponse]:
    prompt = _find_prompt(
        db,
        quick_prompt_id,
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    if prompt is None:
        raise HTTPException(status_code=404, detail="Quick prompt not found")

    updates = data.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is not None:
        prompt.title = updates["title"].strip()
    if "text" in updates and updates["text"] is not None:
        prompt.text = updates["text"].strip()
    if "icon" in updates:
        prompt.icon = updates["icon"]
    if "sort_order" in updates and updates["sort_order"] is not None:
        prompt.sort_order = updates["sort_order"]
    if "is_active" in updates:
        prompt.is_active = updates["is_active"]
    if "meta" in updates or "show_in_empty_chat" in updates:
        prompt.meta = _merge_meta(
            prompt.meta,
            updates.get("meta"),
            show_in_empty_chat=updates.get("show_in_empty_chat"),
        )

    db.commit()
    db.refresh(prompt)
    return SuccessResponse.create(
        data=_serialize(prompt),
        message="Global quick prompt updated successfully",
    )


@router.delete(
    "/admin/quick-prompts/{quick_prompt_id}",
    response_model=SuccessResponse[None],
)
def delete_admin_quick_prompt(
    quick_prompt_id: str,
    db: Session = Depends(get_db),
    _current_user: APIAuthenticatedUser = Depends(
        require_permission("console", "manage_skills")
    ),
) -> SuccessResponse[None]:
    prompt = _find_prompt(
        db,
        quick_prompt_id,
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    if prompt is None:
        raise HTTPException(status_code=404, detail="Quick prompt not found")
    prompt.is_active = False
    db.commit()
    return SuccessResponse.create(
        data=None,
        message="Global quick prompt deleted successfully",
    )
