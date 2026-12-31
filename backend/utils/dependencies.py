"""
Authentication dependencies for FastAPI endpoints.
"""
import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

import settings
from cruds.auth import Users
from cruds.db import get_db
from services import auth_service
from utils.security import verify_token

logger = logging.getLogger(__name__)

# Security scheme (only enforced when auth is enabled)
security = HTTPBearer(auto_error=False)


def is_admin_email(email: Optional[str]) -> bool:
    """Return True when the email is configured as a platform admin via env."""
    if not email:
        return False
    return email.strip().lower() in settings.ADMIN_EMAILS


def is_effective_admin(user: Any) -> bool:
    """Return True if the user is an admin via DB flag or ADMIN_EMAILS env."""
    if user is None:
        return False
    if getattr(user, "is_admin", False):
        return True
    return is_admin_email(getattr(user, "email", None))


def resolve_effective_user_id(
    current_user: Any, requested_user_id: Optional[str] = None
) -> str:
    """Return the user_id a request should act as / be billed for.

    A client-supplied ``user_id`` (from the request body) is honored ONLY for
    effective admins, to support on-behalf-of / support flows. For every other
    caller we force the authenticated identity from the JWT.

    Without this, a caller could put an arbitrary ``user_id`` in the body to
    spend another user's token credit — or, more importantly, mint an endless
    supply of fresh 500k credit pools by sending a new random id per request,
    defeating the per-user limit entirely from a single account.
    """
    authenticated_id = str(getattr(current_user, "user_id", "") or "")
    requested = str(requested_user_id or "").strip()
    if requested and requested != authenticated_id:
        if is_effective_admin(current_user):
            return requested
        logger.warning(
            "Ignoring client-supplied user_id %r for non-admin user %s",
            requested,
            authenticated_id,
        )
    return authenticated_id


class MockUser:
    """Mock user returned when auth is disabled in local development."""

    def __init__(self):
        self.user_id = settings.DEFAULT_USER_ID
        self.email = settings.DEFAULT_USER_EMAIL
        self.name = settings.DEFAULT_USER_NAME
        self.email_verified = True
        self.is_active = True
        self.is_admin = True
        self.avatar_url = None
        self.last_login_at = None
        self.created_at = None
        self.updated_at = None
        self.meta = {"mock": True, "auth_disabled": True}

    def to_json(self):
        return {
            "user_id": self.user_id,
            "email": self.email,
            "name": self.name,
            "email_verified": self.email_verified,
            "is_active": self.is_active,
            "is_admin": self.is_admin,
            "avatar_url": self.avatar_url,
            "meta": self.meta,
        }


@dataclass
class APIAuthenticatedUser:
    user_id: str
    email: str
    name: str
    is_active: bool = True
    is_admin: bool = False
    email_verified: bool = True
    avatar_url: Optional[str] = None
    workspace_id: Optional[str] = None
    enc_token: Optional[str] = None
    auth_header: Optional[str] = None
    access_token: Optional[str] = None
    auth_source: str = "bearer"
    meta: Optional[dict] = None


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Users:
    """
    Get current authenticated user.
    Returns mock user if AUTH_ENABLED=false.
    
    Args:
        request: FastAPI request object
        credentials: HTTP Bearer token
        db: Database session
    
    Returns:
        User object (real or mock)
    
    Raises:
        HTTPException: If authentication fails and auth is enabled
    """
    # If auth is disabled, return mock user
    if not settings.AUTH_ENABLED:
        return MockUser()
    
    # Auth is enabled - require authentication
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated. Please provide a valid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    token = credentials.credentials
    
    # Verify JWT token
    payload = verify_token(token, token_type="access")
    
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials. Token may be invalid or expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    user_id = payload.get("user_id")
    
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )
    
    # Get user from database
    user = await auth_service.get_user_by_id(db, user_id)
    
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    return user


async def get_business_api_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> APIAuthenticatedUser:
    """Business APIs now use the same native JWT auth path as `/auth/me`."""
    user = await get_current_user(request, credentials, db)
    return APIAuthenticatedUser(
        user_id=str(user.user_id),
        email=user.email,
        name=user.name or "",
        is_active=user.is_active,
        is_admin=is_effective_admin(user),
        email_verified=user.email_verified,
        avatar_url=user.avatar_url,
        workspace_id=None,
        enc_token=None,
        auth_header=(f"Bearer {credentials.credentials}" if credentials else None),
        access_token=(credentials.credentials if credentials else None),
        auth_source="mock" if isinstance(user, MockUser) else "bearer",
        meta=user.meta,
    )


async def get_current_user_optional(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Optional[Users]:
    """
    Optional authentication - returns None if not authenticated.
    Returns mock user if AUTH_ENABLED=false.
    
    This is useful for endpoints that work differently for authenticated
    vs unauthenticated users.
    
    Args:
        request: FastAPI request object
        credentials: HTTP Bearer token
        db: Database session
    
    Returns:
        User object if authenticated (or mock if auth disabled), None otherwise
    """
    # If auth is disabled, return mock user
    if not settings.AUTH_ENABLED:
        return MockUser()
    
    # Try to authenticate, but don't fail if not authenticated
    if credentials is None:
        return None
    
    try:
        return await get_current_user(request, credentials, db)
    except HTTPException:
        return None


async def get_current_active_user(
    current_user: Users = Depends(get_current_user)
) -> Users:
    """
    Ensure user is active.
    
    This is redundant with get_current_user but kept for clarity
    and future-proofing (e.g., if we add more status checks).
    
    Args:
        current_user: Current user from get_current_user
    
    Returns:
        Active user object
    
    Raises:
        HTTPException: If user is not active
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive. Please contact support.",
        )
    return current_user


async def require_email_verified(
    current_user: Users = Depends(get_current_user)
) -> Users:
    """
    Require that the user's email is verified.
    
    Args:
        current_user: Current user from get_current_user
    
    Returns:
        User with verified email
    
    Raises:
        HTTPException: If email is not verified
    """
    # Skip check if auth is disabled (mock user always has verified email)
    if not settings.AUTH_ENABLED:
        return current_user
    
    if not current_user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email verification required. Please verify your email address.",
        )
    return current_user


def get_client_ip(request: Request) -> Optional[str]:
    """
    Get client IP address from request
    
    Args:
        request: FastAPI request object
    
    Returns:
        Client IP address
    """
    # Check for X-Forwarded-For header (behind proxy/load balancer)
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        # Take the first IP in the chain
        return forwarded_for.split(",")[0].strip()
    
    # Check for X-Real-IP header
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip
    
    # Fall back to direct client
    if request.client:
        return request.client.host
    
    return None


def get_user_agent(request: Request) -> Optional[str]:
    """
    Get user agent from request
    
    Args:
        request: FastAPI request object
    
    Returns:
        User agent string
    """
    return request.headers.get("User-Agent")


async def require_admin(
    current_user: Users = Depends(get_current_user),
) -> Users:
    """Require a user with the simple admin role."""
    if not is_effective_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return current_user


async def resolve_rbac_workspace_id(
    current_user: APIAuthenticatedUser = Depends(get_business_api_user),
) -> str:
    """Legacy compatibility shim after workspace removal."""
    return current_user.user_id


def require_permission(resource: str, action: str) -> Callable[..., APIAuthenticatedUser]:
    """Compatibility shim that maps old RBAC checks onto simple admin-or-user auth."""

    admin_only = resource == "console" or action in {
        "create",
        "update",
        "delete",
        "invoke",
        "manage_agents",
        "manage_skills",
        "manage_users",
        "manage_tools",
        "manage_evals",
        "manage_automations",
        "manage_access_control",
        "view_memory",
        "view_requests",
    }

    async def _checker(
        current_user: APIAuthenticatedUser = Depends(get_business_api_user),
    ) -> APIAuthenticatedUser:
        if admin_only and not (
            current_user.is_admin or is_admin_email(current_user.email)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin access required.",
            )
        return current_user

    return _checker

