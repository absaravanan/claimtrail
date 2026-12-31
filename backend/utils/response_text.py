"""Extract the final user-facing assistant response."""
from typing import Any

def extract_final_reply_text(messages: list[dict[str, Any]]) -> str | None:
    override_text: str | None = None
    for message in reversed(messages or []):
        if message.get("type") != "message":
            continue
        if message.get("role") != "assistant":
            continue
        content = str(message.get("content") or "").strip()
        if not content:
            continue
        additional_kwargs = message.get("additional_kwargs") or {}
        if additional_kwargs.get("guardrail_override"):
            return content
        if override_text is None:
            override_text = content
    return override_text
