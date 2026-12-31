"""
Core authentication service.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

import settings
from cruds.auth import AuthProviderType, AuthProviders, Sessions, Users
from utils.security import generate_session_id, generate_user_id, hash_token

# Domains whose mail servers ignore dots in the local part (so a.b@ == ab@).
_DOT_INSENSITIVE_DOMAINS = {"gmail.com", "googlemail.com"}

# Built-in disposable / throwaway inbox domains. Extend via
# settings.DISPOSABLE_EMAIL_DOMAINS (comma-separated) without a code change.
_BUILTIN_DISPOSABLE_DOMAINS = frozenset({
    "mailinator.com", "guerrillamail.com", "guerrillamail.info", "grr.la",
    "10minutemail.com", "temp-mail.org", "tempmail.com", "yopmail.com",
    "trashmail.com", "getnada.com", "dispostable.com", "maildrop.cc",
    "throwawaymail.com", "fakeinbox.com", "sharklasers.com", "mohmal.com",
    "emailondeck.com", "mailnesia.com", "tempmailo.com", "mintemail.com",
})


def normalize_email(email: str) -> str:
    """Canonicalize an email so aliases collapse to one identity.

    - lowercase + trim
    - drop sub-addressing (``+tag``) from the local part (near-universal)
    - remove dots from the local part on dot-insensitive domains (Gmail)

    Prevents one person from minting unlimited accounts — each with a fresh
    token credit — via ``you+1@gmail.com``, ``y.o.u@gmail.com``, etc.
    """
    email = (email or "").strip().lower()
    if "@" not in email:
        return email
    local, _, domain = email.partition("@")
    local = local.split("+", 1)[0]
    if domain in _DOT_INSENSITIVE_DOMAINS:
        local = local.replace(".", "")
    return f"{local}@{domain}" if local else email


def is_disposable_email(email: str) -> bool:
    """Return True if the email's domain is a known throwaway inbox provider."""
    if not settings.BLOCK_DISPOSABLE_EMAILS:
        return False
    _, _, domain = (email or "").strip().lower().partition("@")
    if not domain:
        return False
    return (
        domain in _BUILTIN_DISPOSABLE_DOMAINS
        or domain in settings.DISPOSABLE_EMAIL_DOMAINS
    )


async def get_user_by_id(db: Session, user_id: str) -> Optional[Users]:
    """Get an active user by ID."""
    return (
        db.query(Users)
        .filter(Users.user_id == user_id, Users.is_active.is_(True))
        .first()
    )


async def get_user_by_email(db: Session, email: str) -> Optional[Users]:
    """Get an active user by email (matched on the canonical form)."""
    return (
        db.query(Users)
        .filter(Users.email == normalize_email(email), Users.is_active.is_(True))
        .first()
    )


async def create_user(
    db: Session,
    email: str,
    name: Optional[str] = None,
    avatar_url: Optional[str] = None,
    email_verified: bool = False,
    meta: Optional[Dict[str, Any]] = None,
    is_admin: bool = False,
) -> Users:
    """Create a new local JWT-authenticated user."""
    user = Users(
        user_id=generate_user_id(),
        email=normalize_email(email),
        name=name,
        avatar_url=avatar_url,
        email_verified=email_verified,
        is_active=True,
        is_admin=is_admin,
        meta=meta or {},
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


async def add_auth_provider(
    db: Session,
    user_id: str,
    provider_type: AuthProviderType,
    provider_user_id: str,
    provider_data: Optional[Dict[str, Any]] = None
) -> AuthProviders:
    """
    Add authentication provider for user
    
    Args:
        db: Database session
        user_id: User's ID
        provider_type: Type of auth provider
        provider_user_id: User ID from the provider
        provider_data: Additional provider data
    
    Returns:
        Created auth provider object
    """
    auth_provider = AuthProviders(
        user_id=user_id,
        provider_type=provider_type,
        provider_user_id=provider_user_id,
        provider_data=provider_data or {}
    )
    
    db.add(auth_provider)
    db.commit()
    db.refresh(auth_provider)
    
    return auth_provider


async def get_user_by_provider(
    db: Session,
    provider_type: AuthProviderType,
    provider_user_id: str
) -> Optional[Users]:
    """Get user by authentication provider"""
    auth_provider = db.query(AuthProviders).filter(
        AuthProviders.provider_type == provider_type,
        AuthProviders.provider_user_id == provider_user_id
    ).first()
    
    if auth_provider:
        return await get_user_by_id(db, auth_provider.user_id)
    
    return None


async def create_session(
    db: Session,
    user_id: str,
    refresh_token: str,
    device_info: Optional[Dict[str, Any]] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None
) -> Sessions:
    """
    Create a new session
    
    Args:
        db: Database session
        user_id: User's ID
        refresh_token: Refresh token to store
        device_info: Device information
        ip_address: User's IP address
        user_agent: User agent string
    
    Returns:
        Created session object
    """
    session_id = generate_session_id()
    expires_at = datetime.utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    
    session = Sessions(
        session_id=session_id,
        user_id=user_id,
        refresh_token_hash=hash_token(refresh_token),
        device_info=device_info or {},
        ip_address=ip_address,
        user_agent=user_agent,
        expires_at=expires_at,
        is_active=True
    )
    
    db.add(session)
    
    # Clean up old sessions if user has too many
    await cleanup_old_sessions(db, user_id)
    
    db.commit()
    db.refresh(session)
    
    return session


async def cleanup_old_sessions(db: Session, user_id: str) -> None:
    """Remove expired sessions and limit active sessions per user"""
    # Delete expired sessions
    db.query(Sessions).filter(
        Sessions.user_id == user_id,
        Sessions.expires_at < datetime.utcnow()
    ).delete()
    
    # Get active sessions ordered by last used
    active_sessions = db.query(Sessions).filter(
        Sessions.user_id == user_id,
        Sessions.is_active == True,
        Sessions.expires_at > datetime.utcnow()
    ).order_by(Sessions.last_used_at.desc()).all()
    
    # Keep only the most recent sessions
    if len(active_sessions) >= settings.MAX_ACTIVE_SESSIONS_PER_USER:
        sessions_to_deactivate = active_sessions[settings.MAX_ACTIVE_SESSIONS_PER_USER - 1:]
        for session in sessions_to_deactivate:
            session.is_active = False
    
    db.commit()


async def verify_session(db: Session, refresh_token: str) -> Optional[Sessions]:
    """
    Verify a refresh token and return the session
    
    Args:
        db: Database session
        refresh_token: Refresh token to verify
    
    Returns:
        Session object if valid, None otherwise
    """
    token_hash = hash_token(refresh_token)
    
    session = db.query(Sessions).filter(
        Sessions.refresh_token_hash == token_hash,
        Sessions.is_active == True,
        Sessions.expires_at > datetime.utcnow()
    ).first()
    
    if session:
        # Update last used timestamp
        session.last_used_at = datetime.utcnow()
        db.commit()
    
    return session


async def invalidate_session(db: Session, session_id: str) -> bool:
    """
    Invalidate a session (logout)
    
    Args:
        db: Database session
        session_id: Session ID to invalidate
    
    Returns:
        True if session was invalidated, False otherwise
    """
    session = db.query(Sessions).filter(Sessions.session_id == session_id).first()
    
    if session:
        session.is_active = False
        db.commit()
        return True
    
    return False


async def invalidate_all_user_sessions(db: Session, user_id: str) -> int:
    """
    Invalidate all sessions for a user (logout all devices)
    
    Args:
        db: Database session
        user_id: User's ID
    
    Returns:
        Number of sessions invalidated
    """
    count = db.query(Sessions).filter(
        Sessions.user_id == user_id,
        Sessions.is_active == True
    ).update({"is_active": False})
    
    db.commit()
    return count


async def update_last_login(db: Session, user_id: str) -> None:
    """Update user's last login timestamp"""
    user = await get_user_by_id(db, user_id)
    if user:
        user.last_login_at = datetime.utcnow()
        db.commit()

