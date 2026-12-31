"""
Compatibility shim for legacy RBAC imports.

The workspace RBAC matrix has been removed. Callers should migrate to the
native JWT flow plus `users.is_admin`, but these helpers keep older modules
importable during the refactor.
"""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from cruds.auth import Users


_ADMIN_ONLY_ACTIONS = {
    "create",
    "update",
    "delete",
    "invoke",
    "invoke_restricted",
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


def _get_user(db: Session, user_id: Optional[str]) -> Optional[Users]:
    if db is None or not user_id:
        return None
    return db.query(Users).filter(Users.user_id == user_id).first()


def is_platform_owner_email(email: Optional[str]) -> bool:
    return False


def agent_requires_restricted_permission(agent_id: str) -> bool:
    return False


def agent_requires_internal_access(agent_id: str) -> bool:
    return False


def user_can_access_internal_agent(actor_email: Optional[str]) -> bool:
    return False


def should_use_fallback_workspace_for_rbac() -> bool:
    return False


def fallback_workspace_id_for_rbac() -> str:
    return ""


def membership_role_for_workspace(db: Session, user_id: str, workspace_id: str):
    user = _get_user(db, user_id)
    if user is None or not user.is_active:
        return None
    return "admin" if getattr(user, "is_admin", False) else "member"


def user_is_workspace_member(db: Session, user_id: str, workspace_id: str) -> bool:
    user = _get_user(db, user_id)
    return bool(user and user.is_active)


def resolve_workspace_id_for_user(
    db: Session,
    user_id: str,
    workspace_id: Optional[str] = None,
    *,
    actor_email: Optional[str] = None,
) -> Optional[str]:
    return workspace_id or user_id


def user_has_permission(
    db: Session,
    user_id: str,
    workspace_id: str,
    resource: str,
    action: str,
    *,
    actor_email: Optional[str] = None,
) -> bool:
    user = _get_user(db, user_id)
    if user is None or not user.is_active:
        return False

    if resource == "console" or action in _ADMIN_ONLY_ACTIONS:
        return bool(getattr(user, "is_admin", False))

    return True


def list_effective_permissions(
    db: Session,
    user_id: str,
    workspace_id: str,
    *,
    actor_email: Optional[str] = None,
) -> dict[str, Any]:
    user = _get_user(db, user_id)
    is_admin = bool(user and getattr(user, "is_admin", False))
    permissions = ["*"] if is_admin else ["read", "invoke"]
    return {
        "workspace_id": workspace_id,
        "role": "admin" if is_admin else "user",
        "permissions": permissions,
    }


def validate_matrix_payload(entries: list[dict[str, Any]]) -> None:
    raise NotImplementedError("Workspace RBAC has been removed.")


def replace_role_permissions(db: Session, entries: list[dict[str, Any]]) -> None:
    raise NotImplementedError("Workspace RBAC has been removed.")


def matrix_as_dicts(db: Session) -> list[dict[str, Any]]:
    return []
