import logging
from typing import Any

from langgraph.types import Command

logger = logging.getLogger(__name__)


_GENERIC_RESUME_MESSAGES = {
    "component submitted.",
    "output reviewed.",
}








def is_resume_request(resume: bool | None, resume_values: Any) -> bool:
    return bool(resume or resume_values is not None)


def normalize_resume_text(message: str | None) -> str | None:
    if message is None:
        return None

    normalized = message.strip()
    if not normalized:
        return None

    if normalized.lower() in _GENERIC_RESUME_MESSAGES:
        return None

    return normalized


def build_resume_command(
    resume_payload: Any,
    resume_text: str | None,
) -> Command:
    # Resume submissions continue an interrupted tool call. Injecting a
    # HumanMessage here can place a new user turn between an assistant
    # tool call and its ToolMessage, which violates the OpenAI message
    # ordering contract.
    #
    # The submitted note is still persisted to the conversation DB for UI
    # visibility, but the graph should resume only with the structured payload.
    normalize_resume_text(resume_text)
    return Command(resume=resume_payload)








