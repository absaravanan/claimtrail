"""Inbox API: notifications for the signed-in user (own + broadcasts to their audiences)."""

from __future__ import annotations

from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from cruds.db import get_db
from services import notifications as svc
from utils.dependencies import APIAuthenticatedUser, get_business_api_user, is_admin_email, require_permission

router = APIRouter()


def _audiences(user: APIAuthenticatedUser) -> list[str]:
    return svc.audiences_for(is_admin=bool(user.is_admin or is_admin_email(user.email)))


class ReceiptPatch(BaseModel):
    read: Optional[bool] = None
    archived: Optional[bool] = None
    pinned: Optional[bool] = None


class NotificationIn(BaseModel):
    title: str
    body: str = ""
    kind: Literal["message", "insight", "alert", "digest", "report", "failure"] = "message"
    severity: Literal["info", "success", "warning", "critical"] = "info"
    data: dict[str, Any] = Field(default_factory=dict)
    user_id: Optional[str] = None
    audience: Optional[str] = None


@router.get("/notifications")
def list_notifications(
    status: Literal["inbox", "unread", "archived", "all"] = "inbox",
    kind: Optional[str] = None,
    q: Optional[str] = None,
    page: int = 1,
    page_size: int = Query(default=30, le=200),
    user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows, total = svc.list_feed(
        db,
        user_id=user.user_id,
        audiences=_audiences(user),
        status=status,
        kind=kind,
        q=q,
        limit=page_size,
        offset=(max(page, 1) - 1) * page_size,
    )
    return {
        "data": rows,
        "total_count": total,
        "page": page,
        "page_size": page_size,
        "unread_count": svc.unread_count(db, user_id=user.user_id, audiences=_audiences(user)),
    }


@router.get("/notifications/unread-count")
def unread_count(user: APIAuthenticatedUser = Depends(get_business_api_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"data": {"unread": svc.unread_count(db, user_id=user.user_id, audiences=_audiences(user))}}


@router.post("/notifications/read-all")
def read_all(user: APIAuthenticatedUser = Depends(get_business_api_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"data": {"marked": svc.mark_all_read(db, user_id=user.user_id, audiences=_audiences(user))}}


@router.get("/notifications/{notification_id}")
def get_notification(
    notification_id: str, user: APIAuthenticatedUser = Depends(get_business_api_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    row = svc.get_visible(db, notification_id, user_id=user.user_id, audiences=_audiences(user))
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    receipt = svc.update_receipt(db, notification_id, user_id=user.user_id, read=True)
    return {"data": svc.serialize(row, receipt)}


@router.patch("/notifications/{notification_id}")
def patch_notification(
    notification_id: str,
    body: ReceiptPatch,
    user: APIAuthenticatedUser = Depends(get_business_api_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = svc.get_visible(db, notification_id, user_id=user.user_id, audiences=_audiences(user))
    if row is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    receipt = svc.update_receipt(db, notification_id, user_id=user.user_id, **body.model_dump())
    return {"data": svc.serialize(row, receipt)}


@router.post("/notifications", status_code=201)
def send_notification(
    body: NotificationIn,
    user: APIAuthenticatedUser = Depends(require_permission("console", "manage_automations")),
) -> dict[str, Any]:
    """Admins (and integrations) can post to a user or an audience."""
    nid = svc.notify(
        body.title,
        body.body,
        kind=body.kind,
        severity=body.severity,
        data=body.data,
        user_id=body.user_id,
        audience=body.audience,
        source_kind="user",
        source_ref=user.user_id,
        source_name=user.name or user.email,
    )
    return {"data": {"notification_id": nid}}
