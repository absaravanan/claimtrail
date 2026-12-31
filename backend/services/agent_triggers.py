from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class TriggerEvent:
    trigger_type: str
    trigger_ref: str | None
    conversation_id: str | None
    request_id: str | None
    workspace_id: str | None
    user_id: str | None
    trigger_agent_id: str | None = None
    llm_model: str | None = None
    meta: dict[str, Any] | None = None


@dataclass(frozen=True)
class TriggerTarget:
    agent_id: str
    payload_builder: Callable[[TriggerEvent], dict[str, Any]]
    meta_builder: Callable[[TriggerEvent], dict[str, Any]] | None = None


def _memory_extraction_payload(event: TriggerEvent) -> dict[str, Any]:
    if not event.request_id or not event.conversation_id:
        raise ValueError("Memory extraction trigger requires request_id and conversation_id")
    return {
        "source_request_id": event.request_id,
        "conversation_id": event.conversation_id,
        "workspace_id": event.workspace_id,
        "user_id": event.user_id,
        "trigger_type": event.trigger_type,
        "trigger_ref": event.trigger_ref or event.request_id,
        "trigger_agent_id": event.trigger_agent_id,
        "llm_model": event.llm_model,
        "kind": "background_trigger",
    }


def _default_meta(event: TriggerEvent) -> dict[str, Any]:
    return {
        "trigger_type": event.trigger_type,
        "trigger_ref": event.trigger_ref,
        "conversation_id": event.conversation_id,
        "request_id": event.request_id,
        "workspace_id": event.workspace_id,
        "user_id": event.user_id,
        "trigger_agent_id": event.trigger_agent_id,
        **(event.meta or {}),
    }


TRIGGER_TARGETS: dict[str, tuple[TriggerTarget, ...]] = {
    "conversation_end": (
        TriggerTarget(
            agent_id="memory_extraction_agent",
            payload_builder=_memory_extraction_payload,
            meta_builder=_default_meta,
        ),
    ),
}


def resolve_trigger_targets(event: TriggerEvent) -> list[tuple[TriggerTarget, dict[str, Any], dict[str, Any]]]:
    keys = [event.trigger_type]
    if event.trigger_type == "after_agent" and event.trigger_agent_id:
        keys.insert(0, f"after_agent:{event.trigger_agent_id}")

    resolved: list[tuple[TriggerTarget, dict[str, Any], dict[str, Any]]] = []
    for key in keys:
        for target in TRIGGER_TARGETS.get(key, ()):
            from services.agents import get_agent_runtime_definition
            if get_agent_runtime_definition(target.agent_id) is None:
                continue
            payload = target.payload_builder(event)
            meta = target.meta_builder(event) if target.meta_builder else {}
            resolved.append((target, payload, meta))
    return resolved
