import logging
import re
import time
from typing import Optional

from fastapi import HTTPException, Request, status
from slowapi import Limiter
from slowapi.util import get_remote_address

from settings import (
    RATE_LIMIT_ENABLED,
    RATE_LIMIT_DEFAULT,
    RATE_LIMIT_GLOBAL,
    REDIS_URL,
)
from utils.security import verify_token

logger = logging.getLogger(__name__)

_LIMIT_RE = re.compile(r"(\d+)\s*/\s*(second|minute|hour|day)")
_WINDOW_SECONDS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
_ACCESS_TOKEN_COOKIE_NAMES = ("access_token", "accessToken")


def _payload_user_id(payload: dict | None) -> Optional[str]:
    if not payload:
        return None
    uid = payload.get("user_id") or payload.get("sub")
    return str(uid) if uid else None


def _extract_user_id_from_request(request: Request) -> Optional[str]:
    """Extract user ID from the local JWT access token without a DB call."""
    state_user = getattr(getattr(request, "state", None), "current_user", None)
    state_user_id = getattr(state_user, "user_id", None)
    if state_user_id:
        return str(state_user_id)

    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:]
        payload = verify_token(token, token_type="access")
        user_id = _payload_user_id(payload)
        if user_id:
            return user_id

    for name in _ACCESS_TOKEN_COOKIE_NAMES:
        cookie_val = request.cookies.get(name)
        if not cookie_val:
            continue
        payload = verify_token(cookie_val, token_type="access")
        user_id = _payload_user_id(payload)
        if user_id:
            return user_id

    return None


def ip_key_func(request: Request) -> str:
    """Rate-limit key based on client IP."""
    return get_remote_address(request)


def user_key_func(request: Request) -> str:
    """Rate-limit key based on authenticated user ID, falling back to IP."""
    uid = _extract_user_id_from_request(request)
    if uid:
        return f"user:{uid}"
    return get_remote_address(request)


def _build_storage_uri() -> Optional[str]:
    if not REDIS_URL:
        return None
    return REDIS_URL


_storage_uri = _build_storage_uri()
if _storage_uri:
    logger.info("Rate limiter using Redis storage: %s", _storage_uri.split("@")[-1])
else:
    logger.warning(
        "REDIS_URL not configured — rate limiter will use in-memory storage "
        "(not suitable for multi-worker deployments)"
    )

limiter = Limiter(
    key_func=ip_key_func,
    default_limits=[RATE_LIMIT_GLOBAL],
    storage_uri=_storage_uri,
    enabled=RATE_LIMIT_ENABLED,
    strategy="fixed-window",
)


# ---------------------------------------------------------------------------
# Per-user default rate limit implemented as a FastAPI dependency.
# This is applied to all authenticated router groups so individual endpoints
# don't need the @limiter.limit decorator or an explicit Request parameter.
# ---------------------------------------------------------------------------

_redis_client = None


def _get_redis():
    """Lazy-init a synchronous Redis client for the per-user dependency."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    if not REDIS_URL:
        return None
    try:
        import redis as _redis_mod
        _redis_client = _redis_mod.from_url(REDIS_URL, decode_responses=True)
        _redis_client.ping()
        return _redis_client
    except Exception:
        logger.warning("Could not connect to Redis for per-user rate limiting")
        return None


def _parse_limit(limit_str: str) -> tuple[int, int]:
    """Parse '60/minute' into (max_requests, window_seconds)."""
    m = _LIMIT_RE.match(limit_str.strip())
    if not m:
        raise ValueError(f"Invalid rate limit format: {limit_str!r}")
    return int(m.group(1)), _WINDOW_SECONDS[m.group(2)]


async def check_default_user_rate_limit(request: Request) -> None:
    """FastAPI dependency that enforces the default per-user rate limit.

    Uses Redis INCR + EXPIRE for a fixed-window counter keyed on user ID.
    Skipped when rate limiting is disabled or Redis is unavailable.
    """
    if not RATE_LIMIT_ENABLED:
        return

    key_value = user_key_func(request)
    if not key_value:
        return

    r = _get_redis()
    if r is None:
        return

    max_requests, window = _parse_limit(RATE_LIMIT_DEFAULT)
    redis_key = f"rl:default:{key_value}:{int(time.time()) // window}"

    try:
        current = r.incr(redis_key)
        if current == 1:
            r.expire(redis_key, window)
        if current > max_requests:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded: {RATE_LIMIT_DEFAULT}",
            )
    except HTTPException:
        raise
    except Exception:
        logger.debug("Redis error in per-user rate limit check, skipping", exc_info=True)
