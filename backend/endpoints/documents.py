import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select, func
from sqlalchemy.orm import Session

from cruds.db import DocumentRecord, FileRecord, get_db
from endpoints.schemas import SuccessResponse, PaginatedResponse
from services.knowledge_mirror import delete_document_from_mirror
from services.document_processor import (
    EmptyDocumentContentError,
    process_document,
    reprocess_document,
)
from services.document_search import delete_embeddings
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    is_admin_email,
)

log = logging.getLogger(__name__)
router = APIRouter()


def _is_admin(user: APIAuthenticatedUser) -> bool:
    return bool(getattr(user, "is_admin", False) or is_admin_email(user.email))


def _effective_workspace_id(
    workspace_id: Optional[str],
    current_user: APIAuthenticatedUser,
) -> str:
    """Resolve workspace_id, forcing non-admins to their own user_id scope.

    Documents don't have a dedicated ``created_by`` column; ownership is
    implied by ``workspace_id`` (which historically defaults to the user's
    user_id). Non-admin callers cannot override this, so a user can never
    read/write another user's documents by passing a different
    ``workspace_id`` in the query string.
    """
    if workspace_id and _is_admin(current_user):
        return workspace_id
    return str(current_user.user_id)


def _ensure_document_access(
    record: DocumentRecord, current_user: APIAuthenticatedUser
) -> None:
    if _is_admin(current_user):
        return
    if record.workspace_id == str(current_user.user_id):
        return
    # Hide existence from unauthorised callers.
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Document with id {record.data_id} not found",
    )


def _get_file_store(db: Session, file_id: int) -> FileRecord:
    record = (
        db.query(FileRecord)
        .filter(FileRecord.file_id == file_id, FileRecord.is_active.is_(True))
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File with id {file_id} not found",
        )
    return record


def _get_document(db: Session, document_id: int) -> DocumentRecord:
    record = (
        db.query(DocumentRecord)
        .filter(DocumentRecord.data_id == document_id)
        .first()
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document with id {document_id} not found",
        )
    return record


@router.post("/documents/", status_code=status.HTTP_201_CREATED)
async def create_document(
    workspace_id: Optional[str] = Query(default=None, description="Legacy workspace compatibility shim"),
    file_id: int = Query(..., description="File ID from file-stores"),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Process an uploaded file: extract metadata, chunk,
    and store embeddings."""
    file_store = _get_file_store(db, file_id)
    # Non-admins cannot attach a document to a file they don't own.
    if not _is_admin(current_user) and file_store.workspace_id not in (
        None,
        str(current_user.user_id),
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File with id {file_id} not found",
        )

    try:
        record = process_document(
            db,
            file_store,
            _effective_workspace_id(workspace_id, current_user),
            user_id=current_user.user_id,
        )
    except EmptyDocumentContentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Error processing document")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error processing document: {exc}",
        )

    return SuccessResponse.create(
        data=_document_dict(record),
        message=f"Document '{record.title}' processed successfully",
    )


@router.get("/documents/{document_id}")
def get_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Retrieve a single document by ID."""
    record = _get_document(db, document_id)
    _ensure_document_access(record, current_user)
    return SuccessResponse.create(
        data=_document_dict(record),
        message="Document retrieved successfully",
    )


@router.get("/documents/")
def list_documents(
    page: int = 1,
    page_size: int = 10,
    workspace_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """List documents for the current user scope.

    Admins may pass an explicit ``workspace_id`` to inspect another
    workspace. Any ``workspace_id`` supplied by a non-admin is ignored
    and the caller always sees only their own documents.
    """
    query = select(DocumentRecord).filter(
        DocumentRecord.is_active.is_(True)
    )
    query = query.filter(
        DocumentRecord.workspace_id
        == _effective_workspace_id(workspace_id, current_user)
    )

    total_count = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar()

    offset = (page - 1) * page_size
    rows = (
        db.execute(
            query.order_by(DocumentRecord.created_at.desc())
            .offset(offset)
            .limit(page_size)
        )
        .scalars()
        .all()
    )

    return PaginatedResponse.create(
        data=[_document_dict(r) for r in rows],
        total_count=total_count,
        page=page,
        page_size=page_size,
        message=f"Retrieved {len(rows)} documents",
    )


@router.put("/documents/{document_id}")
async def update_document(
    document_id: int,
    file_id: int = Query(
        ..., description="New or existing file ID to reprocess"
    ),
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Reprocess a document with a (possibly new) file."""
    record = _get_document(db, document_id)
    _ensure_document_access(record, current_user)
    file_store = _get_file_store(db, file_id)
    if not _is_admin(current_user) and file_store.workspace_id not in (
        None,
        str(current_user.user_id),
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File with id {file_id} not found",
        )

    try:
        record = reprocess_document(
            db,
            record,
            file_store,
            user_id=current_user.user_id,
        )
    except EmptyDocumentContentError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        log.exception("Error reprocessing document %s", document_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error reprocessing document: {exc}",
        )

    return SuccessResponse.create(
        data=_document_dict(record),
        message=f"Document '{record.title}' reprocessed successfully",
    )


@router.delete("/documents/{document_id}")
def delete_document(
    document_id: int,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
):
    """Delete a document and its embeddings."""
    record = _get_document(db, document_id)
    _ensure_document_access(record, current_user)
    chunk_count = record.data_size or 0

    try:
        delete_document_from_mirror(record.workspace_id, document_id)
        db.delete(record)
        db.commit()
        delete_embeddings(document_id, chunk_count)
    except Exception as exc:
        db.rollback()
        log.exception("Error deleting document %s", document_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Error deleting document: {exc}",
        )

    return SuccessResponse.create(
        data=None,
        message=f"Document {document_id} deleted successfully",
    )


def _document_dict(record: DocumentRecord) -> dict:
    return {
        "data_id": record.data_id,
        "workspace_id": record.workspace_id,
        "file_id": record.file_id,
        "file_type": record.file_type,
        "source_file_name": record.source_file_name,
        "title": record.title,
        "description": record.description,
        "tags": record.table_name_synonyms or [],
        "data_size": record.data_size,
        "is_active": record.is_active,
        "created_at": (
            record.created_at.isoformat()
            if record.created_at else None
        ),
        "updated_at": (
            record.updated_at.isoformat()
            if record.updated_at else None
        ),
        "meta": record.meta or {},
    }
