"""Persisted agent-job failures and user notifications. Legacy table migrations remain intact."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Column, ForeignKey, Index, Integer, String, Text, TIMESTAMP

from sqlalchemy.dialects.postgresql import JSONB

from cruds.db import Base

def _now() -> datetime:
    return datetime.utcnow()

class DeadLetter(Base):
    """Anything that failed permanently: a job, a connector record, a sync."""

    __tablename__ = "dead_letters"

    dead_letter_id = Column(String, primary_key=True)
    # job | connector_record | connector_sync
    source_kind = Column(String, nullable=False, index=True)
    # task name or connection_id
    source_ref = Column(String, nullable=False, index=True)
    stream = Column(String, nullable=True)
    external_id = Column(String, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict, server_default="{}")
    error_class = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    attempts = Column(Integer, nullable=False, default=1, server_default="1")
    # open | retried | resolved | discarded
    status = Column(String, nullable=False, default="open", server_default="open", index=True)
    first_failed_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    last_failed_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now)
    resolved_at = Column(TIMESTAMP(timezone=True), nullable=True)

class Notification(Base):
    """Something an agent, schedule, pipeline or the platform wants a person to see.

    ``user_id`` targets one person; NULL broadcasts to everyone allowed to see
    ``audience`` (NULL audience = all users). Per-user read/archive state lives
    in ``notification_receipts`` so broadcasts work.
    """

    __tablename__ = "notifications"

    notification_id = Column(String, primary_key=True)
    # message | insight | alert | digest | report | failure
    kind = Column(String, nullable=False, default="message", server_default="message", index=True)
    # info | success | warning | critical
    severity = Column(String, nullable=False, default="info", server_default="info")
    title = Column(Text, nullable=False)
    body = Column(Text, nullable=False, default="", server_default="")  # markdown
    # Structured payload rendered by the Inbox: metrics, links, items, table.
    data = Column(JSONB, nullable=False, default=dict, server_default="{}")
    # agent | schedule | pipeline | connector | system | user
    source_kind = Column(String, nullable=False, default="system", server_default="system", index=True)
    source_ref = Column(String, nullable=True, index=True)
    source_name = Column(String, nullable=True)
    agent_id = Column(String, nullable=True, index=True)
    schedule_id = Column(String, nullable=True, index=True)
    run_id = Column(String, nullable=True)
    conversation_id = Column(String, nullable=True)
    user_id = Column(String, nullable=True, index=True)
    workspace_id = Column(String, nullable=True, index=True)
    audience = Column(String, nullable=True, index=True)  # e.g. "admins", "pm", "ai_team"
    dedupe_key = Column(String, nullable=True, unique=True)
    channels = Column(JSONB, nullable=False, default=dict, server_default="{}")  # delivery status per channel
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, default=_now, index=True)
    expires_at = Column(TIMESTAMP(timezone=True), nullable=True)

    __table_args__ = (Index("idx_notifications_feed", "user_id", "audience", "created_at"),)

class NotificationReceipt(Base):
    __tablename__ = "notification_receipts"

    notification_id = Column(
        String, ForeignKey("notifications.notification_id", ondelete="CASCADE"), primary_key=True
    )
    user_id = Column(String, primary_key=True)
    read_at = Column(TIMESTAMP(timezone=True), nullable=True)
    archived_at = Column(TIMESTAMP(timezone=True), nullable=True)
    pinned = Column(Boolean, nullable=False, default=False, server_default="false")

__all__ = [
    "Notification",
    "NotificationReceipt",
    "Connection",
    "ConnectionStream",
    "ConnectorRun",
    "DeadLetter",
    "JobIdempotency",
    "PlatformAlert",
    "RawItem",
    "Schedule",
    "ScheduleRun",
    "SourceCursor",
    "SourceItem",
    "SourceSnapshot",
]
