import uuid
from datetime import datetime, timezone
from typing import Any

from cruds.db import Conversations, SessionLocal


CONVERSATION_PLAN_META_KEY = "conversation_plan"
VALID_PLAN_STATUSES = {
    "draft",
    "approved",
    "in_progress",
    "blocked",
    "completed",
    "skipped",
    "cancelled",
}
VALID_PLANNING_MODES = {"auto", "required", "skipped"}
VALID_PLAN_ITEM_STATUSES = {
    "pending",
    "in_progress",
    "completed",
    "blocked",
    "skipped",
    "failed",
    "cancelled",
}


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_plan_item(raw_item: dict[str, Any]) -> dict[str, str]:
    if not isinstance(raw_item, dict):
        raise ValueError("Each plan item must be a JSON object.")

    item_id = str(raw_item.get("id") or "").strip()
    content = str(raw_item.get("content") or "").strip()
    status = str(raw_item.get("status") or "pending").strip().lower()

    if not item_id:
        raise ValueError("Each plan item must include a non-empty 'id'.")
    if not content:
        raise ValueError("Each plan item must include non-empty 'content'.")
    if status not in VALID_PLAN_ITEM_STATUSES:
        raise ValueError(
            f"Invalid plan item status '{status}'. "
            f"Expected one of {sorted(VALID_PLAN_ITEM_STATUSES)}."
        )

    return {
        "id": item_id,
        "content": content,
        "status": status,
    }


def _normalize_plan_item_patch(raw_item: dict[str, Any]) -> dict[str, str]:
    if not isinstance(raw_item, dict):
        raise ValueError("Each plan item patch must be a JSON object.")

    item_id = str(raw_item.get("id") or "").strip()
    if not item_id:
        raise ValueError("Each plan item patch must include a non-empty 'id'.")

    patch: dict[str, str] = {"id": item_id}

    if "content" in raw_item:
        content = str(raw_item.get("content") or "").strip()
        if content:
            patch["content"] = content

    if "status" in raw_item:
        status = str(raw_item.get("status") or "").strip().lower()
        if status:
            if status not in VALID_PLAN_ITEM_STATUSES:
                raise ValueError(
                    f"Invalid plan item status '{status}'. "
                    f"Expected one of {sorted(VALID_PLAN_ITEM_STATUSES)}."
                )
            patch["status"] = status

    if "content" not in patch and "status" not in patch:
        raise ValueError(
            "Each plan item patch must update at least one of 'content' or "
            "'status'."
        )

    return patch


def _summarize_plan_items(items: list[dict[str, Any]]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    in_progress_ids: list[str] = []

    for item in items:
        status = str(item.get("status") or "pending")
        counts[status] = counts.get(status, 0) + 1
        if status == "in_progress":
            in_progress_ids.append(str(item.get("id") or ""))

    return {
        "items": items,
        "counts": counts,
        "has_in_progress": bool(in_progress_ids),
        "in_progress_ids": in_progress_ids,
    }


def _validate_plan_items(items: list[dict[str, Any]], planning_mode: str) -> None:
    if planning_mode != "skipped" and len(items) == 1:
        raise ValueError("Do not create a single-step plan.")


def _default_conversation_plan() -> dict[str, Any]:
    empty_items = _summarize_plan_items([])
    timestamp = _utcnow_iso()
    return {
        "plan_id": str(uuid.uuid4()),
        "agent_id": None,
        "scope": None,
        "status": "draft",
        "planning_mode": "auto",
        "source_summary": "",
        "summary": "",
        "notes": "",
        "created_at": timestamp,
        "last_updated_at": timestamp,
        **empty_items,
    }


def normalize_conversation_plan(plan: dict[str, Any] | None) -> dict[str, Any]:
    default_plan = _default_conversation_plan()
    if not isinstance(plan, dict):
        return default_plan

    normalized = dict(default_plan)
    normalized["plan_id"] = str(plan.get("plan_id") or default_plan["plan_id"])
    normalized["agent_id"] = plan.get("agent_id")
    normalized["scope"] = plan.get("scope")

    status = str(plan.get("status") or default_plan["status"]).strip().lower()
    if status not in VALID_PLAN_STATUSES:
        status = default_plan["status"]
    normalized["status"] = status

    planning_mode = str(
        plan.get("planning_mode") or default_plan["planning_mode"]
    ).strip().lower()
    if planning_mode not in VALID_PLANNING_MODES:
        planning_mode = default_plan["planning_mode"]
    normalized["planning_mode"] = planning_mode

    normalized["source_summary"] = str(plan.get("source_summary") or "")
    normalized["summary"] = str(plan.get("summary") or "")
    normalized["notes"] = str(plan.get("notes") or "")
    normalized["created_at"] = str(plan.get("created_at") or default_plan["created_at"])
    normalized["last_updated_at"] = str(
        plan.get("last_updated_at") or default_plan["last_updated_at"]
    )

    raw_items = plan.get("items")
    normalized_items = []
    if isinstance(raw_items, list):
        normalized_items = [_normalize_plan_item(item) for item in raw_items]

    _validate_plan_items(normalized_items, normalized["planning_mode"])
    normalized.update(_summarize_plan_items(normalized_items))
    return normalized


def apply_conversation_plan_update(
    current_plan: dict[str, Any] | None,
    *,
    items: list[dict[str, Any]] | None = None,
    merge: bool = True,
    agent_id: str | None = None,
    scope: str | None = None,
    status: str | None = None,
    planning_mode: str | None = None,
    source_summary: str | None = None,
    summary: str | None = None,
    notes: str | None = None,
    plan_id: str | None = None,
    updated_at: str | None = None,
) -> dict[str, Any]:
    base_plan = normalize_conversation_plan(current_plan)

    if plan_id:
        base_plan["plan_id"] = str(plan_id).strip()
    if agent_id is not None:
        base_plan["agent_id"] = agent_id
    if scope is not None:
        base_plan["scope"] = scope
    if source_summary is not None:
        base_plan["source_summary"] = source_summary.strip()
    if summary is not None:
        base_plan["summary"] = summary.strip()
    if notes is not None:
        base_plan["notes"] = notes.strip()

    next_planning_mode = base_plan["planning_mode"]
    if planning_mode is not None:
        next_planning_mode = planning_mode.strip().lower()
        if next_planning_mode not in VALID_PLANNING_MODES:
            raise ValueError(
                f"Invalid planning_mode '{planning_mode}'. "
                f"Expected one of {sorted(VALID_PLANNING_MODES)}."
            )
        base_plan["planning_mode"] = next_planning_mode

    next_status = base_plan["status"]
    if status is not None:
        next_status = status.strip().lower()
        if next_status not in VALID_PLAN_STATUSES:
            raise ValueError(
                f"Invalid status '{status}'. Expected one of {sorted(VALID_PLAN_STATUSES)}."
            )
        base_plan["status"] = next_status

    next_items = list(base_plan["items"])
    if items is not None:
        if merge:
            normalized_patches = [_normalize_plan_item_patch(item) for item in items]
            merged_items: list[dict[str, str]] = []
            pending_updates = {item["id"]: item for item in normalized_patches}
            for existing_item in next_items:
                existing_id = existing_item["id"]
                patch = pending_updates.pop(existing_id, None)
                if patch is None:
                    merged_items.append(existing_item)
                    continue

                merged_item = dict(existing_item)
                if "content" in patch:
                    merged_item["content"] = patch["content"]
                if "status" in patch:
                    merged_item["status"] = patch["status"]
                merged_items.append(merged_item)

            for patch in normalized_patches:
                pending_patch = pending_updates.pop(patch["id"], None)
                if pending_patch is None:
                    continue
                merged_items.append(_normalize_plan_item(pending_patch))
            next_items = merged_items
        else:
            normalized_updates = [_normalize_plan_item(item) for item in items]
            next_items = normalized_updates

    _validate_plan_items(next_items, next_planning_mode)

    base_plan.update(_summarize_plan_items(next_items))
    base_plan["last_updated_at"] = updated_at or _utcnow_iso()
    return base_plan


def get_conversation_plan(conversation_id: str) -> dict[str, Any] | None:
    db = SessionLocal()
    try:
        conversation = (
            db.query(Conversations)
            .filter(Conversations.conversation_id == conversation_id)
            .first()
        )
        if conversation is None:
            return None

        plan = (conversation.meta or {}).get(CONVERSATION_PLAN_META_KEY)
        if not isinstance(plan, dict):
            return None
        return normalize_conversation_plan(plan)
    finally:
        db.close()


def persist_conversation_plan(conversation_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    db = SessionLocal()
    try:
        conversation = (
            db.query(Conversations)
            .filter(Conversations.conversation_id == conversation_id)
            .first()
        )
        if conversation is None:
            raise ValueError(f"Conversation '{conversation_id}' was not found.")

        normalized_plan = normalize_conversation_plan(plan)
        normalized_plan["last_updated_at"] = _utcnow_iso()

        conversation_meta = dict(conversation.meta or {})
        conversation_meta[CONVERSATION_PLAN_META_KEY] = normalized_plan
        conversation.meta = conversation_meta
        conversation.updated_at = datetime.now()

        db.commit()
        return normalized_plan
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def upsert_conversation_plan(
    conversation_id: str,
    *,
    items: list[dict[str, Any]] | None = None,
    merge: bool = True,
    agent_id: str | None = None,
    scope: str | None = None,
    status: str | None = None,
    planning_mode: str | None = None,
    source_summary: str | None = None,
    summary: str | None = None,
    notes: str | None = None,
    plan_id: str | None = None,
) -> dict[str, Any]:
    current_plan = get_conversation_plan(conversation_id)
    next_plan = apply_conversation_plan_update(
        current_plan,
        items=items,
        merge=merge,
        agent_id=agent_id,
        scope=scope,
        status=status,
        planning_mode=planning_mode,
        source_summary=source_summary,
        summary=summary,
        notes=notes,
        plan_id=plan_id,
    )
    return persist_conversation_plan(conversation_id, next_plan)
