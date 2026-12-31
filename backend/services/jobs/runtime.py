"""Persist failure records for background agent jobs."""
from datetime import datetime, timezone
from typing import Any
import uuid

def _now() -> datetime:
    return datetime.now(timezone.utc)

def record_dead_letter(
    *,
    source_kind: str,
    source_ref: str,
    payload: dict[str, Any],
    error: BaseException | str,
    attempts: int = 1,
    stream: str | None = None,
    external_id: str | None = None,
    error_class: str | None = None,
) -> str:
    """Insert or bump an open dead letter for the same (kind, ref, stream, external_id)."""
    from cruds.db import SessionLocal
    from cruds.platform_models import DeadLetter

    message = str(error) if not isinstance(error, str) else error
    cls_name = error_class or (type(error).__name__ if not isinstance(error, str) else None)
    db = SessionLocal()
    try:
        existing = None
        if external_id is not None:
            existing = (
                db.query(DeadLetter)
                .filter(
                    DeadLetter.source_kind == source_kind,
                    DeadLetter.source_ref == source_ref,
                    DeadLetter.stream == stream,
                    DeadLetter.external_id == external_id,
                    DeadLetter.status == "open",
                )
                .first()
            )
        if existing:
            existing.attempts = (existing.attempts or 0) + attempts
            existing.last_failed_at = _now()
            existing.error_message = message[:10000]
            existing.error_class = cls_name
            dl_id = existing.dead_letter_id
        else:
            dl_id = str(uuid.uuid4())
            db.add(
                DeadLetter(
                    dead_letter_id=dl_id,
                    source_kind=source_kind,
                    source_ref=source_ref,
                    stream=stream,
                    external_id=external_id,
                    payload=_jsonable(payload),
                    error_class=cls_name,
                    error_message=message[:10000],
                    attempts=attempts,
                )
            )
        db.commit()
        return dl_id
    finally:
        db.close()

def _jsonable(value: Any) -> Any:
    import json

    try:
        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return {"repr": repr(value)}
