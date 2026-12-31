"""Which agents can run in background jobs and evaluations."""

from __future__ import annotations

from typing import Any

from agents.registry import get_registered_agent
from services.agents import list_agent_runtime_definitions

SUPPORTED_REQUEST_MODELS = {
    "ConversationRequest": "conversation",
}


def validate_background_agent(agent_id: str) -> tuple[str, str]:
    """Return (agent_id, request_model_key); raise ValueError if it cannot run unattended."""
    registration = get_registered_agent(agent_id)
    request_model_name = registration.request_model.__name__
    key = SUPPORTED_REQUEST_MODELS.get(request_model_name)
    if key is None:
        raise ValueError(f"Agent '{agent_id}' uses unsupported request model '{request_model_name}'")
    return registration.agent_id, key


def list_background_agents() -> list[dict[str, Any]]:
    agents = []
    for definition in list_agent_runtime_definitions():
        try:
            _, request_model_key = validate_background_agent(definition.agent_id)
        except ValueError:
            continue
        agents.append(
            {
                "agent_id": definition.agent_id,
                "display_name": definition.name,
                "description": definition.description,
                "runtime_kind": definition.runtime_kind,
                "request_model_key": request_model_key,
            }
        )
    return sorted(agents, key=lambda item: item["display_name"].lower())
