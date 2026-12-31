from typing import Any, Iterable, Optional

from langchain.messages import ToolMessage as LangchainToolMessage
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage as CoreToolMessage

_TOOL_MESSAGE_TYPES = (LangchainToolMessage, CoreToolMessage)


def _extract_tool_call_id(tool_call: Any) -> Optional[str]:
    if isinstance(tool_call, dict):
        tool_call_id = tool_call.get("id")
    else:
        tool_call_id = getattr(tool_call, "id", None)
    return tool_call_id if isinstance(tool_call_id, str) and tool_call_id else None


def _message_has_visible_content(message: BaseMessage) -> bool:
    content = getattr(message, "content", None)
    if content is None:
        return False
    if isinstance(content, str):
        return bool(content)
    if isinstance(content, Iterable):
        return bool(list(content))
    return True


def _strip_tool_calls(message: BaseMessage) -> AIMessage | None:
    if hasattr(message, "model_copy"):
        stripped = message.model_copy(
            update={
                "tool_calls": [],
                "invalid_tool_calls": [],
                "tool_call_chunks": [],
            }
        )
        return stripped if _message_has_visible_content(stripped) else None

    stripped = AIMessage(
        content=getattr(message, "content", ""),
        id=getattr(message, "id", None),
        name=getattr(message, "name", None),
        additional_kwargs=getattr(message, "additional_kwargs", {}),
        response_metadata=getattr(message, "response_metadata", {}),
    )
    return stripped if _message_has_visible_content(stripped) else None


def sanitize_tool_call_history(
    messages: list[BaseMessage],
) -> tuple[list[BaseMessage], bool]:
    answered_ids = {
        getattr(message, "tool_call_id")
        for message in messages
        if isinstance(message, _TOOL_MESSAGE_TYPES)
        and isinstance(getattr(message, "tool_call_id", None), str)
        and getattr(message, "tool_call_id")
    }

    prefiltered: list[BaseMessage] = []
    allowed_tool_call_ids: set[str] = set()
    changed = False

    for message in messages:
        if isinstance(message, _TOOL_MESSAGE_TYPES):
            prefiltered.append(message)
            continue

        tool_calls = getattr(message, "tool_calls", None)
        if not tool_calls:
            prefiltered.append(message)
            continue

        tool_call_ids = [
            tool_call_id
            for tool_call_id in (
                _extract_tool_call_id(tool_call) for tool_call in tool_calls
            )
            if tool_call_id
        ]
        if tool_call_ids and all(
            tool_call_id in answered_ids for tool_call_id in tool_call_ids
        ):
            allowed_tool_call_ids.update(tool_call_ids)
            prefiltered.append(message)
            continue

        stripped = _strip_tool_calls(message)
        if stripped is not None:
            prefiltered.append(stripped)
        changed = True

    sanitized: list[BaseMessage] = []
    seen_allowed_tool_calls: set[str] = set()
    for message in prefiltered:
        tool_calls = getattr(message, "tool_calls", None)
        if tool_calls:
            seen_allowed_tool_calls.update(
                tool_call_id
                for tool_call_id in (
                    _extract_tool_call_id(tool_call) for tool_call in tool_calls
                )
                if tool_call_id and tool_call_id in allowed_tool_call_ids
            )
            sanitized.append(message)
            continue

        if isinstance(message, _TOOL_MESSAGE_TYPES):
            tool_call_id = getattr(message, "tool_call_id", None)
            if tool_call_id in seen_allowed_tool_calls:
                sanitized.append(message)
            else:
                changed = True
            continue

        sanitized.append(message)

    return sanitized, changed
