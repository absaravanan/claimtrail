"""Agent tool: post a notification to the Inbox."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, Optional

from langchain.tools import ToolRuntime
from langchain_core.tools import InjectedToolArg, tool
from pydantic import BaseModel, Field

from endpoints.schemas import ContextSchema


class Metric(BaseModel):
    label: str
    value: Any
    delta: Optional[str] = Field(default=None, description='Change vs. previous period, e.g. "+12%"')
    unit: Optional[str] = None


class Link(BaseModel):
    label: str
    url: str


class ListItem(BaseModel):
    title: str
    url: Optional[str] = None
    note: Optional[str] = None


@tool
def notify_user(
    title: str,
    message: str,
    kind: Literal["message", "insight", "alert", "digest", "report"] = "message",
    severity: Literal["info", "success", "warning", "critical"] = "info",
    metrics: Optional[list[Metric]] = None,
    links: Optional[list[Link]] = None,
    items: Optional[list[ListItem]] = None,
    audience: Optional[str] = None,
    runtime: Annotated[ToolRuntime[ContextSchema], InjectedToolArg] = None,
) -> str:
    """Send a notification to the user's Inbox: something they should know even if they are not in this chat.

    Use it for findings from background work, insights worth acting on, alerts, and digests.
    Keep `title` to one line; `message` is markdown. Add `metrics` (label/value/delta) for an
    insight card, `links` to sources, and `items` for a list of findings. Do not use it to
    repeat what you are already telling the user in the conversation.
    """
    from services.jobs.system_user import is_system_user
    from services.notifications import notification_context, notify

    ctx = runtime.context if runtime is not None else None
    run = notification_context.get() or {}
    user_id = getattr(ctx, "user_id", None)
    if is_system_user(user_id):
        user_id = run.get("user_id")  # background run: the schedule decides who hears about it
    data: dict[str, Any] = {}
    if metrics:
        data["metrics"] = [m.model_dump(exclude_none=True) if hasattr(m, "model_dump") else m for m in metrics]
    if links:
        data["links"] = [x.model_dump(exclude_none=True) if hasattr(x, "model_dump") else x for x in links]
    if items:
        data["items"] = [x.model_dump(exclude_none=True) if hasattr(x, "model_dump") else x for x in items]
    agent_id = getattr(ctx, "current_agent_id", None)
    nid = notify(
        title,
        message,
        kind=kind,
        severity=severity,
        data=data,
        user_id=None if (audience and not user_id) else user_id,
        audience=audience or run.get("audience"),
        workspace_id=getattr(ctx, "workspace_id", None),
        source_kind="schedule" if run.get("schedule_id") else "agent",
        source_ref=run.get("schedule_id") or agent_id,
        source_name=run.get("schedule_name") or agent_id,
        agent_id=agent_id,
        schedule_id=run.get("schedule_id"),
        run_id=run.get("run_id"),
        conversation_id=getattr(ctx, "conversation_id", None),
    )
    return json.dumps({"status": "sent", "notification_id": nid})
