import hashlib
import logging
import re
import time
import unicodedata
from io import BytesIO
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import StreamingResponse
from PIL import Image
from sqlalchemy.orm import Session

from cruds.db import FileRecord, get_db
from endpoints.schemas import FileStore, PaginatedResponse, SuccessResponse
from settings import FILES_DIR, CONVERSATIONS_DIR
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
    is_admin_email,
)

log = logging.getLogger(__name__)

router = APIRouter()
public_router = APIRouter()

CHUNK_SIZE = 1024 * 64  # 64 KB
MAX_FILENAME_LEN = 200
_UNSAFE_CHARS = re.compile(r'[\x00-\x1f<>:"/\\|?*]')


def _md5_digest(raw: bytes) -> str:
    return hashlib.md5(raw).hexdigest()


def _get_ext(name: str | None) -> str:
    if not name:
        return ""
    return Path(name).suffix.lower()


def _clean_name(raw) -> str:
    txt = str(raw).strip() if raw else ""
    if not txt:
        return ""
    txt = _UNSAFE_CHARS.sub("_", txt).strip(". ")
    if not txt:
        return "file"
    if len(txt) > MAX_FILENAME_LEN:
        stem, ext = Path(txt).stem, Path(txt).suffix
        txt = stem[: MAX_FILENAME_LEN - len(ext)] + ext
    return txt


def _safe_disposition_name(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name or "file")
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _clean_name(ascii_name).replace('"', "'")
    return cleaned or "file"


def _content_disposition_value(name: str) -> str:
    fallback = _safe_disposition_name(name)
    encoded_name = quote(name or "file", safe="")
    return (
        f'attachment; filename="{fallback}"; '
        f"filename*=UTF-8''{encoded_name}"
    )


async def _read_image_info(upload: UploadFile) -> dict:
    if not (upload.content_type or "").startswith("image/"):
        return {}
    try:
        await upload.seek(0)
        blob = await upload.read()
        await upload.seek(0)
        img = Image.open(BytesIO(blob))
        w, h = img.size
        info: dict = {
            "image_width": w,
            "image_height": h,
            "image_resolution": f"{w}x{h}",
        }
        if img.format:
            info["image_format"] = img.format
        if img.mode:
            info["image_mode"] = img.mode
        return info
    except Exception as exc:
        log.warning("Could not extract image info: %s", exc)
        return {}


def _stream_file(p: Path, chunk: int = CHUNK_SIZE) -> Iterator[bytes]:
    with p.open("rb") as fh:
        while block := fh.read(chunk):
            yield block


def _lookup_active_record(db: Session, fid: int) -> FileRecord | None:
    return (
        db.query(FileRecord)
        .filter(FileRecord.file_id == fid, FileRecord.is_active.is_(True))
        .first()
    )


def _is_admin(user: APIAuthenticatedUser) -> bool:
    return bool(getattr(user, "is_admin", False) or is_admin_email(user.email))


def _effective_workspace_id(
    workspace_id: Optional[str],
    current_user: APIAuthenticatedUser,
) -> str:
    """Non-admins always get their own user_id as workspace."""
    if workspace_id and _is_admin(current_user):
        return workspace_id
    return str(current_user.user_id)


def _ensure_file_access(
    record: FileRecord, current_user: APIAuthenticatedUser
) -> None:
    if _is_admin(current_user):
        return
    if record.workspace_id == str(current_user.user_id):
        return
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"File source with id {record.file_id} not found",
    )


# ---------------------------------------------------------------------------
# Public endpoints (no auth)
#
# The download endpoint is intentionally public so that file URLs embedded
# in chat output remain reachable (e.g. from email/export targets that do
# not carry the session cookie). This is a known trade-off: a caller who
# can guess a numeric ``file_id`` + ``filename`` pair can read the file.
# ---------------------------------------------------------------------------


@public_router.get("/file-stores/download/{file_id}/{filename:path}")
async def serve_file(
    file_id: int,
    filename: str,
    db: Session = Depends(get_db),
):
    decoded = unquote(filename)
    if "%" in decoded:
        decoded = unquote(decoded)

    record = _lookup_active_record(db, file_id)

    if record is None:
        log.info("Download miss for file_id=%d (%s)", file_id, decoded)
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=(
                f"File source with id {file_id} not found. "
                "The file may have been deleted or the URL "
                "is incorrect."
            ),
        )

    disk_path = Path(record.location_reference)
    if not disk_path.is_file():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail="File not found on server",
        )

    disposition = _content_disposition_value(record.source_reference or "file")
    mime = record.file_type or "application/octet-stream"

    return StreamingResponse(
        _stream_file(disk_path),
        media_type=mime,
        headers={
            "Content-Disposition": disposition,
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Methods": "GET",
            "Access-Control-Allow-Headers": "Content-Type",
        },
    )


# ---------------------------------------------------------------------------
# Authenticated endpoints
# ---------------------------------------------------------------------------


@router.post(
    "/file-stores/upload/",
    response_model=SuccessResponse[FileStore],
)
async def handle_upload(
    workspace_id: str,
    file: UploadFile = File(...),
    allow_duplicates: bool = True,
    conversation_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[FileStore]:
    # Non-admins are always forced into their own workspace, regardless of
    # what they put in the query string. Admins can upload into an
    # arbitrary workspace (e.g. impersonation / backfills).
    effective_workspace = _effective_workspace_id(workspace_id, current_user)

    if conversation_id:
        ws_path = Path(CONVERSATIONS_DIR) / str(effective_workspace) / conversation_id
    else:
        ws_path = Path(FILES_DIR) / str(effective_workspace)
    ws_path.mkdir(parents=True, exist_ok=True)

    img_info = await _read_image_info(file)

    await file.seek(0)
    content = await file.read()
    await file.seek(0)
    digest = _md5_digest(content)

    ext = _get_ext(file.filename)
    target = ws_path / f"{digest}{ext}"

    if target.exists():
        if not allow_duplicates:
            raise HTTPException(400, detail="Duplicate file detected.")
        target = ws_path / f"{digest}_{int(time.time() * 1000)}{ext}"

    try:
        target.write_bytes(content)
    except OSError as exc:
        raise HTTPException(500, detail=f"File upload failed: {exc}")

    record = FileRecord(
        workspace_id=effective_workspace,
        source="upload",
        source_reference=_clean_name(file.filename),
        location="ftp",
        location_reference=str(target),
        file_type=file.content_type,
        file_extension=ext,
        file_size=file.size,
        meta=img_info,
    )

    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"Error creating data source: {exc}",
        )

    return SuccessResponse.create(
        data=FileStore.model_validate(record),
        message=f"File '{file.filename}' uploaded successfully",
    )


@router.get(
    "/file-stores/{file_id}",
    response_model=SuccessResponse[FileStore],
)
async def fetch_file_detail(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[FileStore]:
    record = _lookup_active_record(db, file_id)
    if record is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"File source with id {file_id} not found",
        )
    _ensure_file_access(record, current_user)
    return SuccessResponse.create(
        data=FileStore.model_validate(record),
        message="File details retrieved successfully",
    )


@router.get("/file-stores", response_model=PaginatedResponse[FileStore])
async def list_stored_files(
    workspace_id: Optional[str] = None,
    page: int = 1,
    page_size: int = 10,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> PaginatedResponse[FileStore]:
    base = db.query(FileRecord).filter(FileRecord.is_active.is_(True))
    base = base.filter(
        FileRecord.workspace_id
        == _effective_workspace_id(workspace_id, current_user)
    )
    total = base.count()
    skip = (page - 1) * page_size
    rows = (
        base.order_by(FileRecord.created_at.desc())
        .offset(skip)
        .limit(page_size)
        .all()
    )
    items = [FileStore.model_validate(r) for r in rows]

    return PaginatedResponse.create(
        data=items,
        total_count=total,
        page=page,
        page_size=page_size,
        message=f"Retrieved {len(items)} files",
    )


@router.delete(
    "/file-stores/{file_id}",
    response_model=SuccessResponse[dict],
    status_code=status.HTTP_200_OK,
)
async def remove_file(
    file_id: int,
    db: Session = Depends(get_db),
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> SuccessResponse[dict]:
    record = _lookup_active_record(db, file_id)
    if record is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            detail=f"File source with id {file_id} not found",
        )
    _ensure_file_access(record, current_user)

    disk_path = Path(record.location_reference)
    original_name = record.source_reference
    payload = {"file_id": file_id, "filename": original_name}

    if not disk_path.exists():
        db.delete(record)
        db.commit()
        return SuccessResponse.create(
            data=payload,
            message="File record deleted, but file was not found on disk",
        )

    try:
        disk_path.unlink()
    except OSError as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"File deletion failed: {exc}",
        )

    db.delete(record)
    db.commit()

    return SuccessResponse.create(
        data=payload, message="File deleted successfully",
    )
