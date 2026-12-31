"""Endpoints exposing the current user's RBAC view.

After the workspace RBAC matrix was removed, the frontend still calls
``/me/rbac`` to decide whether to render the admin console. This module
provides a small shim that returns a flat permission list derived from the
user's ``is_admin`` flag, including support for ADMIN_EMAILS env-based
promotions.
"""
from typing import Optional

from fastapi import APIRouter, Depends

from cruds.auth import Users
from services.token_credits import get_user_credit_summary
from utils.dependencies import get_current_user, is_effective_admin

router = APIRouter(prefix="/me")


_ADMIN_PERMISSIONS = (
    "console:access",
    "console:view_requests",
    "console:view_feedback",
    "console:manage_agents",
    "console:manage_automations",
    "console:manage_evals",
    "console:manage_tools",
    "console:manage_users",
    "console:manage_access_control",
    "console:manage_skills",
    "console:view_memory",
)


@router.get("/rbac")
async def get_me_rbac(
    current_user: Users = Depends(get_current_user),
) -> dict:
    """Return the effective permission list for the current user."""
    admin = is_effective_admin(current_user)
    permissions = list(_ADMIN_PERMISSIONS) if admin else []
    role: Optional[str] = "admin" if admin else "member"
    workspace_id = str(getattr(current_user, "user_id", "") or "")

    return {
        "data": {
            "permissions": permissions,
            "role": role,
            "workspace_id": workspace_id,
        },
        "status": "SUCCESS",
        "message": "Permissions retrieved",
    }


@router.get("/token-credits")
async def get_me_token_credits(
    current_user: Users = Depends(get_current_user),
) -> dict:
    """Return the current user's LLM token credit balance."""
    summary = get_user_credit_summary(str(current_user.user_id))
    return {
        "data": summary,
        "status": "SUCCESS",
        "message": "Token credits retrieved",
    }
