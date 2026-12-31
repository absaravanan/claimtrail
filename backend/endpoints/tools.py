import io
import inspect
import uuid
from typing import Annotated, Optional, get_args, get_origin, get_type_hints, Union

import pandas as pd
from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from langchain_core.tools import InjectedToolArg, InjectedToolCallId
from pydantic import create_model

from endpoints.schemas import (
    MemoryCreate,
    MemoryResponse,
    PaginatedResponse,
    SuccessResponse,
)
from cruds.db import MemoryScopeType, MemoryType, SessionLocal
from services.memory_manager import (
    count_memory_records,
    delete_memory_record,
    delete_scope_memories,
    get_memory_record,
    list_memory_records,
    upsert_memory_record,
)
from tools import ALL_TOOLS
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    is_admin_email,
    require_permission,
)


def _is_admin(user: APIAuthenticatedUser) -> bool:
    return bool(getattr(user, "is_admin", False) or is_admin_email(user.email))

router = APIRouter()


# ---------------------------------------------------------------------------
# Generic LangChain tool exposition
# ---------------------------------------------------------------------------

INJECTED_MARKERS = (InjectedToolCallId, InjectedToolArg)


def _is_injected(annotation) -> bool:
    if get_origin(annotation) is Annotated:
        return any(
            isinstance(arg, INJECTED_MARKERS) or arg in INJECTED_MARKERS
            for arg in get_args(annotation)[1:]
        )
    return False


def _extract_base_type(annotation):
    if get_origin(annotation) is Annotated:
        args = get_args(annotation)
        return args[0], (args[1] if len(args) > 1 else None)
    return annotation, None


def _request_model_for(tool_func):
    sig = inspect.signature(tool_func.func)
    hints = get_type_hints(tool_func.func, include_extras=True)

    fields = {}
    for name, param in sig.parameters.items():
        if name not in hints or _is_injected(hints[name]):
            continue
        base_type, _desc = _extract_base_type(hints[name])
        default = ... if param.default is param.empty else param.default
        fields[name] = (base_type, default)

    return create_model(f"{tool_func.name.title()}Request", **fields)


def expose_langchain_tools(
    app: Union[APIRouter, FastAPI], tools: list, prefix: str = "/tools"
):
    for tool_func in tools:
        if getattr(tool_func, "name", "") in __import__("tools.research", fromlist=["TOOL_NAMES"]).TOOL_NAMES:
            continue  # Request-scoped tools cannot run as stateless HTTP endpoints.
        try:
            RequestModel = _request_model_for(tool_func)

            def _make_endpoint(t, Model=RequestModel):
                async def _handler(request: Model):
                    try:
                        result = t.func(**request.dict())
                        return SuccessResponse.create(
                            data={"output": result},
                            message=f"Tool '{t.name}' executed successfully",
                        )
                    except Exception as e:
                        raise HTTPException(
                            status_code=500,
                            detail=f"Tool execution failed: {str(e)}",
                        )

                _handler.__name__ = f"{t.name}_endpoint"
                return _handler

            path = f"{prefix}/{tool_func.name}"
            app.post(
                path,
                response_model=SuccessResponse[dict],
                tags=["Tools"],
                description=tool_func.description,
                dependencies=[Depends(require_permission("tool", "invoke"))],
            )(_make_endpoint(tool_func))

            print(f"Exposed tool '{tool_func.name}' at {path}")
        except Exception as e:
            print(f"Failed to expose tool '{tool_func.name}': {str(e)}")


# ---------------------------------------------------------------------------
# Admin memory endpoint (cross-workspace)
# ---------------------------------------------------------------------------

@router.get(
    "/admin/memories",
    response_model=PaginatedResponse[MemoryResponse],
)
def list_admin_memories(
    page: int = 1,
    page_size: int = 20,
    workspace_id: Optional[str] = Query(default=None),
    scope_type: Optional[str] = Query(default=None),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> PaginatedResponse[MemoryResponse]:
    """List memories.

    Admins can browse every memory across the system (and may filter by
    ``workspace_id``). Non-admins only ever see their own user-scoped
    memories regardless of the parameters they pass; this is the same
    listing that powers the in-chat sidepane.
    """
    from cruds.db import AgentMemory, MemoryStatus

    resolved_scope: MemoryScopeType | None = None
    if scope_type:
        try:
            resolved_scope = MemoryScopeType(scope_type)
        except ValueError:
            pass

    is_admin = _is_admin(current_user)
    offset = (page - 1) * page_size
    db = SessionLocal()
    try:
        query = db.query(AgentMemory).filter(AgentMemory.status != MemoryStatus.DELETED)
        if not is_admin:
            # Lock non-admin callers to their own user-scoped memories.
            query = query.filter(
                AgentMemory.scope_type == MemoryScopeType.USER,
                AgentMemory.user_id == current_user.user_id,
            )
        else:
            if workspace_id:
                query = query.filter(AgentMemory.workspace_id == workspace_id)
            if resolved_scope is not None:
                query = query.filter(AgentMemory.scope_type == resolved_scope)

        total = query.count()
        items = (
            query.order_by(AgentMemory.updated_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )
    finally:
        db.close()
    return PaginatedResponse.create(
        data=[MemoryResponse.from_record(m) for m in items],
        total_count=total,
        page=page,
        page_size=page_size,
        message=f"Memories retrieved (page {page})",
    )


# ---------------------------------------------------------------------------
# Memory CRUD endpoints
# ---------------------------------------------------------------------------

@router.post(
    "/tools/memories/{workspace_id}",
    response_model=SuccessResponse[str],
)
def create_memory(
    workspace_id: str,
    data: MemoryCreate,
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "create")),
) -> SuccessResponse[str]:
    _ = workspace_id
    result = upsert_memory_record(
        scope_type=MemoryScopeType.USER,
        user_id=current_user.user_id,
        memory_type=MemoryType.OTHER,
        content=data.content,
        context=data.context or "",
        source="memory_api",
        meta={"created_via": "memory_api"},
    )
    return SuccessResponse.create(
        data=result.memory_id,
        message=f"Memory created with ID {result.memory_id}",
    )


@router.put(
    "/tools/memories/{workspace_id}",
    description="Update or add a new memory if not exists",
    response_model=SuccessResponse[str],
)
def upsert_memory(
    workspace_id: str,
    data: MemoryCreate,
    memory_id: uuid.UUID,
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "update")),
) -> SuccessResponse[str]:
    _ = workspace_id
    result = upsert_memory_record(
        scope_type=MemoryScopeType.USER,
        user_id=current_user.user_id,
        memory_type=MemoryType.OTHER,
        content=data.content,
        context=data.context or "",
        memory_id=str(memory_id),
        source="memory_api",
        meta={"created_via": "memory_api"},
    )
    return SuccessResponse.create(
        data=result.memory_id, message=f"Memory {memory_id} updated successfully"
    )


@router.get(
    "/tools/memories/{workspace_id}",
    response_model=PaginatedResponse[MemoryResponse],
)
def read_memories(
    workspace_id: str,
    page: int = 1,
    page_size: int = 10,
    scope_type: Optional[str] = Query(
        default=None,
        description="Filter by scope type (user/workspace). Omit to return all scopes.",
    ),
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "read")),
) -> PaginatedResponse[MemoryResponse]:
    _ = workspace_id
    resolved_scope = MemoryScopeType.USER
    if scope_type and scope_type.lower() not in {"user", "workspace"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported memory scope filter",
        )

    offset = (page - 1) * page_size
    db = SessionLocal()
    try:
        total = count_memory_records(
            db,
            scope_type=resolved_scope,
            user_id=current_user.user_id,
        )
        items = list_memory_records(
            db,
            scope_type=resolved_scope,
            user_id=current_user.user_id,
            limit=page_size,
            offset=offset,
        )
    finally:
        db.close()
    return PaginatedResponse.create(
        data=[MemoryResponse.from_record(m) for m in items],
        total_count=total,
        page=page,
        page_size=page_size,
        message=f"Retrieved memories for the current user (page {page})",
    )


@router.delete(
    "/tools/memories/{workspace_id}/{memory_id}",
    response_model=SuccessResponse[None],
    description="Delete a specific memory",
)
def delete_memories(
    workspace_id: str,
    memory_id: uuid.UUID,
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "delete")),
) -> SuccessResponse[None]:
    _ = workspace_id
    # Verify the memory exists AND belongs to the caller before deleting.
    # Without this check, any authenticated user could delete any memory
    # by id.
    db = SessionLocal()
    try:
        record = get_memory_record(db, str(memory_id))
    finally:
        db.close()
    if record is None or record.user_id != current_user.user_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Memory {memory_id} not found",
        )
    delete_memory_record(str(memory_id), reason="memory_api_delete")
    return SuccessResponse.create(
        data=None, message=f"Memory {memory_id} deleted successfully"
    )


@router.delete(
    "/tools/memories/{workspace_id}",
    response_model=SuccessResponse[None],
    description="Delete all memories for a workspace",
)
def delete_all_memories(
    workspace_id: str,
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "delete")),
) -> SuccessResponse[None]:
    _ = workspace_id
    delete_scope_memories(
        scope_type=MemoryScopeType.USER,
        user_id=current_user.user_id,
        reason="memory_api_delete_all",
    )
    return SuccessResponse.create(
        data=None,
        message="All user memories deleted successfully",
    )


# ---------------------------------------------------------------------------
# Bulk upload (CSV / Excel)
# ---------------------------------------------------------------------------

ALLOWED_EXTENSIONS = (".csv", ".xlsx")


@router.post(
    "/tools/memories/{workspace_id}/upload/file",
    response_model=SuccessResponse[dict],
)
async def upload_memories(
    workspace_id: str,
    file: UploadFile = File(...),
    current_user: APIAuthenticatedUser = Depends(require_permission("tool", "create")),
) -> SuccessResponse[dict]:
    _ = workspace_id
    if not file.filename.endswith(ALLOWED_EXTENSIONS):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only .csv or .xlsx files are supported",
        )

    try:
        raw = await file.read()
        df = (
            pd.read_csv(io.StringIO(raw.decode("utf-8")), quotechar='"')
            if file.filename.endswith(".csv")
            else pd.read_excel(io.BytesIO(raw))
        )
        if df.empty:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File appears to be empty or improperly formatted",
            )
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CSV file has invalid encoding. Please use UTF-8.",
        )
    except pd.errors.ParserError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid format"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error processing file: {str(e)}",
        )

    if "content" not in df.columns:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must contain a 'content' column",
        )

    count = 0
    for _, row in df.iterrows():
        content = row.get("Content", row.get("content"))
        if content == "" or pd.isna(content):
            continue
        context = row.get("Context", row.get("context", "none"))
        context = str(context) if not pd.isna(context) else "none"
        upsert_memory_record(
            scope_type=MemoryScopeType.USER,
            user_id=current_user.user_id,
            memory_type=MemoryType.OTHER,
            content=str(content),
            context=context,
            source="memory_bulk_upload",
            meta={"created_via": "memory_bulk_upload"},
        )
        count += 1

    return SuccessResponse.create(
        data={"uploaded_count": count},
        message=(
            f"Successfully uploaded {count} "
            f"memories from {file.filename}"
        ),
    )


# ---------------------------------------------------------------------------
# Auto-expose all discovered tools & listing endpoint
# ---------------------------------------------------------------------------

expose_langchain_tools(router, ALL_TOOLS)


@router.get("/tools")
async def list_tools():
    return {
        "tools": [
            {
                "name": t.name,
                "description": t.description,
                "endpoint": f"/tools/{t.name}",
            }
            for t in ALL_TOOLS
        ]
    }
