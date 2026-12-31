from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from cruds.auth import Users
from cruds.db import SessionLocal

PROXY_AFFINITY_META_KEY = "browser_proxy_affinity"
_DEFAULT_MAX_AGE_HOURS = 20


def _max_affinity_age() -> timedelta:
    raw_value = (os.getenv("BROWSER_PROXY_AFFINITY_MAX_HOURS") or "").strip()
    if not raw_value:
        return timedelta(hours=_DEFAULT_MAX_AGE_HOURS)
    try:
        hours = int(raw_value)
    except ValueError:
        return timedelta(hours=_DEFAULT_MAX_AGE_HOURS)
    return timedelta(hours=max(hours, 1))


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _serialize_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat()


def _parse_dt(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return (
            value.astimezone(timezone.utc)
            if value.tzinfo is not None
            else value.replace(tzinfo=timezone.utc)
        )
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    try:
        parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _new_seed(user_id: str) -> str:
    return f"{user_id}-{uuid.uuid4().hex}"


def _normalize_affinity(payload: Any) -> dict[str, Any]:
    data = payload if isinstance(payload, dict) else {}
    version = data.get("version")
    try:
        normalized_version = int(version)
    except (TypeError, ValueError):
        normalized_version = 0
    return {
        "seed": str(data.get("seed") or "").strip() or None,
        "expires_at": _parse_dt(data.get("expires_at")),
        "rotated_at": _parse_dt(data.get("rotated_at")),
        "last_seen_at": _parse_dt(data.get("last_seen_at")),
        "last_rotation_reason": str(data.get("last_rotation_reason") or "").strip()
        or None,
        "version": normalized_version,
    }


def _serialized_affinity(payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "seed": payload.get("seed"),
        "expires_at": _serialize_dt(payload.get("expires_at")),
        "rotated_at": _serialize_dt(payload.get("rotated_at")),
        "last_seen_at": _serialize_dt(payload.get("last_seen_at")),
        "last_rotation_reason": payload.get("last_rotation_reason"),
        "version": int(payload.get("version") or 0),
    }


def resolve_user_proxy_affinity(user_id: str | None) -> dict[str, Any] | None:
    if not user_id:
        return None

    db = SessionLocal()
    try:
        user = (
            db.query(Users)
            .filter(Users.user_id == user_id)
            .with_for_update()
            .first()
        )
        if user is None:
            return None

        now = _utcnow()
        user_meta = dict(user.meta or {})
        affinity = _normalize_affinity(user_meta.get(PROXY_AFFINITY_META_KEY))
        if affinity["seed"] and affinity["expires_at"] and now < affinity["expires_at"]:
            return _serialized_affinity(affinity)

        version = affinity["version"] + 1
        rotation_reason = "expired" if affinity["seed"] else "created"
        updated = {
            "seed": _new_seed(user_id),
            "expires_at": now + _max_affinity_age(),
            "rotated_at": now,
            "last_seen_at": now,
            "last_rotation_reason": rotation_reason,
            "version": version,
        }
        user_meta[PROXY_AFFINITY_META_KEY] = _serialized_affinity(updated)
        user.meta = user_meta
        db.commit()
        return _serialized_affinity(updated)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def sync_user_proxy_affinity(
    user_id: str | None,
    *,
    seed: str | None,
    expires_at: Any = None,
    rotation_reason: str | None = None,
) -> dict[str, Any] | None:
    normalized_seed = str(seed or "").strip()
    if not user_id or not normalized_seed:
        return None

    db = SessionLocal()
    try:
        user = (
            db.query(Users)
            .filter(Users.user_id == user_id)
            .with_for_update()
            .first()
        )
        if user is None:
            return None

        now = _utcnow()
        resolved_expires_at = _parse_dt(expires_at) or (now + _max_affinity_age())
        user_meta = dict(user.meta or {})
        affinity = _normalize_affinity(user_meta.get(PROXY_AFFINITY_META_KEY))

        changed = False
        if affinity["seed"] != normalized_seed:
            affinity["seed"] = normalized_seed
            affinity["rotated_at"] = now
            affinity["last_rotation_reason"] = rotation_reason or "browser_status"
            affinity["version"] = affinity["version"] + 1
            changed = True

        if affinity["expires_at"] != resolved_expires_at:
            affinity["expires_at"] = resolved_expires_at
            changed = True

        if affinity["last_seen_at"] is None:
            changed = True
        affinity["last_seen_at"] = now

        if not changed:
            return _serialized_affinity(affinity)

        user_meta[PROXY_AFFINITY_META_KEY] = _serialized_affinity(affinity)
        user.meta = user_meta
        db.commit()
        return _serialized_affinity(affinity)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
