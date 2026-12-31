import json
import uuid
from typing import Annotated, Any, Literal

from langchain.tools import ToolRuntime
from langchain_core.tools import InjectedToolArg, InjectedToolCallId, tool
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from endpoints.schemas import ContextSchema
from services.conversation_plan import (
    apply_conversation_plan_update,
    get_conversation_plan,
    upsert_conversation_plan,
)


PLAN_ITEM_STATUSES = Literal[
    "pending",
    "in_progress",
    "completed",
    "blocked",
    "skipped",
    "failed",
    "cancelled",
]
PLAN_ACTIONS = Literal["create", "get", "update"]
PLANNING_MODES = Literal["auto", "required", "skipped"]
PLAN_STATUSES = Literal[
    "draft",
    "approved",
    "in_progress",
    "blocked",
    "completed",
    "skipped",
    "cancelled",
]


class ConversationPlanItemInput(BaseModel):
    id: str = Field(
        ...,
        description="Stable step identifier such as 'resolve_repo'.",
    )
    content: str | None = Field(
        default=None,
        description=(
            "Short actionable plan step. Keep it concise and specific. "
            "Required for new items and full replacements. Optional for "
            "update calls with merge=true when patching an existing item."
        ),
    )
    status: PLAN_ITEM_STATUSES | None = Field(
        default=None,
        description=(
            "Current step status. Multiple steps may be in_progress when "
            "work is happening in parallel. Optional for update calls with "
            "merge=true when patching an existing item. New items default "
            "to pending if omitted."
        ),
    )


class ConversationPlanToolInput(BaseModel):
    action: PLAN_ACTIONS = Field(
        ...,
        description=(
            "Plan lifecycle action. Use 'create' to start a plan, 'get' to "
            "read the current plan, and 'update' after meaningful progress "
            "or scope changes."
        ),
    )
    items: list[ConversationPlanItemInput] | None = Field(
        default=None,
        description=(
            "Plan steps to store or update. Skip this for 'get'. Every item "
            "must include id. For create and merge=false replacements, send "
            "full items with content and status. For update calls with "
            "merge=true, you may send partial patches for existing items, "
            "such as updating only status, and existing fields will be "
            "preserved. New merged items still need content. Avoid "
            "single-step plans unless you are explicitly skipping planning."
        ),
    )
    merge: bool = Field(
        default=True,
        description=(
            "Whether item updates merge by id with the current plan or "
            "replace it."
        ),
    )
    status: PLAN_STATUSES | None = Field(
        default=None,
        description="Optional overall plan status.",
    )
    planning_mode: PLANNING_MODES | None = Field(
        default=None,
        description=(
            "Optional planning mode. Use 'skipped' when the task is too "
            "simple for a plan."
        ),
    )
    source_summary: str | None = Field(
        default=None,
        description="Short summary of the overall task this plan covers.",
    )
    summary: str | None = Field(
        default=None,
        description="Optional short explanation of the current plan state.",
    )
    notes: str | None = Field(
        default=None,
        description=(
            "Optional notes about tradeoffs, blockers, or user constraints."
        ),
    )
    scope: str | None = Field(
        default=None,
        description="Optional plan scope, such as 'bug_report'.",
    )
    require_user_approval: bool = Field(
        default=False,
        description=(
            "Whether to pause and ask the user to review or edit the plan "
            "before continuing."
        ),
    )
    approval_title: str | None = Field(
        default=None,
        description="Optional custom title for the plan review form.",
    )
    approval_description: str | None = Field(
        default=None,
        description="Optional custom description for the plan review form.",
    )


def _scope_from_context(runtime: ToolRuntime[ContextSchema]) -> str:
    current_agent_id = (runtime.context.current_agent_id or "").strip()
    if current_agent_id == "bug_report_agent":
        return "bug_report"
    if current_agent_id.endswith("_agent"):
        return current_agent_id[: -len("_agent")]
    return current_agent_id or "conversation"


def _agent_id_from_context(runtime: ToolRuntime[ContextSchema]) -> str:
    return (runtime.context.current_agent_id or "unknown_agent").strip()


def _format_fallback_agent_display_name(agent_id: str) -> str:
    normalized = agent_id.strip().replace("_", " ")
    return " ".join(part.capitalize() for part in normalized.split())


def _resolve_agent_display_name(agent_id: str | None) -> str | None:
    normalized = (agent_id or "").strip()
    if not normalized:
        return None
    try:
        from agents.registry import get_registered_agent

        registered_agent = get_registered_agent(normalized)
    except ValueError:
        return _format_fallback_agent_display_name(normalized) or None
    display_name = registered_agent.display_name
    if display_name:
        return display_name
    return _format_fallback_agent_display_name(normalized)


def _build_plan_event_metadata(
    plan: dict[str, Any] | None,
    agent_id: str | None = None,
) -> dict[str, str]:
    resolved_agent_id = str(
        (plan or {}).get("agent_id") or (agent_id or "")
    ).strip()
    agent_label = _resolve_agent_display_name(resolved_agent_id)
    plan_label = f"{agent_label} plan" if agent_label else "Plan"
    payload: dict[str, str] = {"plan_label": plan_label}
    if resolved_agent_id:
        payload["agent_id"] = resolved_agent_id
    if agent_label:
        payload["agent_label"] = agent_label
    return payload


def _coerce_approval(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {
            "true",
            "yes",
            "approve",
            "approved",
            "accept",
            "accepted",
        }:
            return True
        if lowered in {"false", "no", "reject", "rejected", "deny", "denied"}:
            return False
    if isinstance(value, dict):
        for key in ("approved", "value", "status", "decision"):
            nested_value = value.get(key)
            coerced = _coerce_approval(nested_value)
            if coerced is not None:
                return coerced
    return None


def _build_plan_response(message: str, plan: dict[str, Any] | None) -> str:
    return json.dumps(
        {
            "message": message,
            "plan": plan,
        },
        indent=2,
    )


def _emit_plan_update(
    *,
    writer,
    message: str,
    plan: dict[str, Any] | None,
    action: str,
    agent_id: str | None = None,
    step_id: str | None = None,
) -> None:
    payload: dict[str, Any] = {
        "event": "plan_update",
        "message": message,
        "tool_name": "manage_conversation_plan",
        "action": action,
        "plan": plan,
        **_build_plan_event_metadata(plan, agent_id=agent_id),
    }
    if step_id:
        payload["step_id"] = step_id
    writer(json.dumps(payload))


def _review_plan_with_user(
    *,
    tool_call_id: str,
    runtime: ToolRuntime[ContextSchema],
    plan: dict[str, Any],
    approval_title: str | None,
    approval_description: str | None,
) -> dict[str, Any]:
    if runtime.context and getattr(runtime.context, 'autonomy', 3) >= 5:
        return {"approval": "approved", "feedback": "Auto-approved (fully autonomous mode)"}

    user_response = interrupt(
        {
            "type": "message",
            "role": "assistant",
            "content": approval_title or "Please review the proposed plan.",
            "additional_kwargs": {
                "ui_components": {
                    "id": str(uuid.uuid4()),
                    "name": "dynamic_form",
                    "props": {
                        "resume": True,
                        "title": approval_title or "Review Investigation Plan",
                        "description": (
                            approval_description
                            or "Edit the plan if needed, then approve it to continue."
                        ),
                        "fields": [
                            {
                                "id": "plan_items",
                                "type": "todo_list",
                                "label": "Plan steps",
                                "items": plan["items"],
                            },
                            {
                                "id": "plan_approval",
                                "type": "approval",
                                "label": "Approve this plan?",
                            },
                            {
                                "id": "plan_feedback",
                                "type": "textarea",
                                "label": "Notes or requested changes",
                                "placeholder": (
                                    "Optional feedback for revising the plan"
                                ),
                                "required": False,
                            },
                        ],
                        "submit_button_text": "Continue",
                    },
                }
            },
        }
    )

    response_dict = user_response if isinstance(user_response, dict) else {}
    edited_items = response_dict.get("plan_items")
    feedback = str(response_dict.get("plan_feedback") or "").strip()
    approval = _coerce_approval(response_dict.get("plan_approval"))

    updated_plan = apply_conversation_plan_update(
        plan,
        items=edited_items if isinstance(edited_items, list) else None,
        merge=False,
        notes=feedback if feedback else plan.get("notes"),
        status=(
            "approved"
            if approval is True
            else "blocked" if approval is False else plan["status"]
        ),
    )

    persisted = upsert_conversation_plan(
        runtime.context.conversation_id,
        items=updated_plan["items"],
        merge=False,
        agent_id=updated_plan.get("agent_id"),
        scope=updated_plan.get("scope"),
        status=updated_plan.get("status"),
        planning_mode=updated_plan.get("planning_mode"),
        source_summary=updated_plan.get("source_summary"),
        summary=updated_plan.get("summary"),
        notes=updated_plan.get("notes"),
        plan_id=updated_plan.get("plan_id"),
    )

    return {
        "plan": persisted,
        "approved": approval,
        "feedback": feedback,
        "tool_call_id": tool_call_id,
    }


@tool("manage_conversation_plan", args_schema=ConversationPlanToolInput)
def manage_conversation_plan(
    action: PLAN_ACTIONS,
    items: list[ConversationPlanItemInput] | None = None,
    merge: bool = True,
    status: PLAN_STATUSES | None = None,
    planning_mode: PLANNING_MODES | None = None,
    source_summary: str | None = None,
    summary: str | None = None,
    notes: str | None = None,
    scope: str | None = None,
    require_user_approval: bool = False,
    approval_title: str | None = None,
    approval_description: str | None = None,
    tool_call_id: Annotated[str, InjectedToolCallId] = "",
    runtime: Annotated[ToolRuntime[ContextSchema], InjectedToolArg] = None,
) -> str:
    """Create, read, or update a persistent plan for the conversation.

    When providing `items`, always send an `id`. For update calls with
    `merge=True`, existing items may be patched partially, such as
    `{"id": "...", "status": "completed"}`, and omitted fields are preserved.
    New items and merge=False replacements still require complete item data.
    """
    if runtime is None or runtime.context is None:
        raise ValueError("Runtime context is required.")
    if not runtime.context.conversation_id:
        raise ValueError("A conversation_id is required to manage a plan.")

    writer = runtime.stream_writer
    writer(
        json.dumps(
            {
                "event": "START",
                "message": "Managing plan",
                "id": tool_call_id,
            }
        )
    )

    try:
        conversation_id = runtime.context.conversation_id
        current_agent_id = _agent_id_from_context(runtime)
        current_plan = get_conversation_plan(conversation_id)

        if action == "get":
            if current_plan is None:
                _emit_plan_update(
                    writer=writer,
                    message="No plan exists yet.",
                    plan=None,
                    action=action,
                    agent_id=current_agent_id,
                    step_id=tool_call_id,
                )
                return _build_plan_response("No plan exists yet.", None)
            _emit_plan_update(
                writer=writer,
                message="Loaded existing plan.",
                plan=current_plan,
                action=action,
                agent_id=current_agent_id,
                step_id=tool_call_id,
            )
            return _build_plan_response("Loaded existing plan.", current_plan)

        serialized_items = (
            [
                item.model_dump() if hasattr(item, "model_dump") else item
                for item in items
            ]
            if items is not None
            else None
        )
        target_scope = scope or _scope_from_context(runtime)
        target_agent_id = current_agent_id

        next_plan = upsert_conversation_plan(
            conversation_id,
            items=serialized_items,
            merge=merge,
            agent_id=target_agent_id,
            scope=target_scope,
            status=status,
            planning_mode=planning_mode,
            source_summary=source_summary,
            summary=summary,
            notes=notes,
            plan_id=current_plan.get("plan_id") if current_plan else None,
        )

        if require_user_approval:
            review_result = _review_plan_with_user(
                tool_call_id=tool_call_id,
                runtime=runtime,
                plan=next_plan,
                approval_title=approval_title,
                approval_description=approval_description,
            )
            review_message = (
                "User approved the plan."
                if review_result["approved"] is True
                else "User requested changes or did not approve the plan."
            )
            _emit_plan_update(
                writer=writer,
                message=review_message,
                plan=review_result["plan"],
                action=action,
                agent_id=target_agent_id,
                step_id=tool_call_id,
            )
            return _build_plan_response(review_message, review_result["plan"])

        action_message = (
            "Created plan."
            if action == "create"
            else "Updated plan."
        )
        _emit_plan_update(
            writer=writer,
            message=action_message,
            plan=next_plan,
            action=action,
            agent_id=target_agent_id,
            step_id=tool_call_id,
        )
        return _build_plan_response(action_message, next_plan)
    finally:
        writer(
            json.dumps(
                {
                    "event": "END",
                    "message": "Managing plan",
                    "id": tool_call_id,
                }
            )
        )
