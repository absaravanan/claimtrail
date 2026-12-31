from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Mapping

from pydantic import BaseModel

from endpoints.schemas import (
    ChatMessage,
    ConversationRequest,
    MemoryExtractionJobRequest,
    MessageRole,
)


AgentFactory = Callable[..., Any]
RequestNormalizer = Callable[[BaseModel, str], ConversationRequest]


def _coerce_mapping(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if isinstance(value, dict):
        return value
    return {}


def _format_json(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def _format_structured_payload(value: Any) -> str:
    payload = _coerce_mapping(value)
    if len(payload) == 1:
        normalized_value = next(iter(payload.values()))
        if isinstance(normalized_value, list):
            cleaned_items = [
                str(item).strip()
                for item in normalized_value
                if str(item).strip()
            ]
            if not cleaned_items:
                return ""
            return "\n".join(f"- {item}" for item in cleaned_items)
        if normalized_value is None:
            return ""
        return str(normalized_value).strip()
    return _format_json(payload)


def _default_request_normalizer(
    value: BaseModel,
    agent_id: str,
) -> ConversationRequest:
    payload = value.model_dump(exclude_none=True)
    payload["agent_id"] = agent_id
    return ConversationRequest.model_validate(payload)




def _memory_extraction_request_normalizer(
    value: MemoryExtractionJobRequest, agent_id: str
) -> ConversationRequest:
    payload = value.model_dump(exclude_none=True)
    source_request_id = payload.pop("source_request_id")
    conversation_id = payload.pop("conversation_id")
    trigger_type = payload.pop("trigger_type", "conversation_end")
    trigger_ref = payload.pop("trigger_ref", None)
    trigger_agent_id = payload.pop("trigger_agent_id", None)

    task_lines = [
        "Run background memory extraction.",
        f"source_request_id: {source_request_id}",
        f"conversation_id: {conversation_id}",
        f"trigger_type: {trigger_type}",
    ]
    if trigger_ref:
        task_lines.append(f"trigger_ref: {trigger_ref}")
    if trigger_agent_id:
        task_lines.append(f"trigger_agent_id: {trigger_agent_id}")

    return ConversationRequest.model_validate(
        {
            **payload,
            "agent_id": agent_id,
            "kind": payload.get("kind") or "background_trigger",
            "messages": [
                ChatMessage(
                    role=MessageRole.user,
                    content="\n".join(task_lines),
                )
            ],
        }
    )


def _create_supervisor_registered(
    user_id: str,
    workspace_id: str,
    checkpointer=None,
    llm_model: str | None = None,
    skill_definitions=None,
    default_skill_ids=None,
    request_id: str | None = None,
    conversation_id: str | None = None,
    autonomy: int | None = None,
):
    from agents.supervisor import create_supervisor

    return create_supervisor(
        user_id=user_id,
        workspace_id=workspace_id,
        checkpointer=checkpointer,
        llm_model=llm_model,
        skill_definitions=skill_definitions,
        default_skill_ids=default_skill_ids,
        request_id=request_id,
        conversation_id=conversation_id,
        autonomy=autonomy,
    )


async def _create_configured_registered_agent(
    user_id: str,
    workspace_id: str,
    checkpointer=None,
    llm_model: str | None = None,
    skill_definitions=None,
    default_skill_ids=None,
    request_id: str | None = None,
    conversation_id: str | None = None,
    autonomy: int | None = None,
    *,
    agent_id: str,
):
    from agents.sub_agents import create_configured_direct_agent

    return await create_configured_direct_agent(
        agent_id=agent_id,
        user_id=user_id,
        workspace_id=workspace_id,
        checkpointer=checkpointer,
        llm_model=llm_model,
        skill_definitions=skill_definitions,
        default_skill_ids=default_skill_ids,
        request_id=request_id,
        conversation_id=conversation_id,
        autonomy=autonomy,
    )


@dataclass(frozen=True)
class RegisteredAgent:
    agent_id: str
    display_name: str
    description: str
    factory: AgentFactory
    message_name: str
    request_model: type[BaseModel] = ConversationRequest
    structured_response_key: str | None = None
    request_normalizer: RequestNormalizer = _default_request_normalizer
    structured_response_source_key: str | None = None
    structured_response_default: Any = None
    allow_background_run: bool = False
    show_in_supervisor: bool = True
    meta: dict[str, Any] = field(default_factory=dict)

    def format_result(self, value: Any) -> str:
        if self.structured_response_key:
            return _format_structured_payload(value)
        return _format_json(value)

    def normalize_request(self, value: BaseModel) -> ConversationRequest:
        return self.request_normalizer(value, self.agent_id)

    def normalize_structured_response(self, value: Any) -> dict[str, Any]:
        payload = _coerce_mapping(value)
        if not self.structured_response_key:
            return payload

        source_key = (
            self.structured_response_source_key
            or self.structured_response_key
        )
        if source_key in payload:
            normalized_value = payload[source_key]
        elif self.structured_response_key in payload:
            normalized_value = payload[self.structured_response_key]
        else:
            normalized_value = self.structured_response_default

        return {self.structured_response_key: normalized_value}


def _request_model_for_key(
    request_model_key: str,
) -> tuple[type[BaseModel], RequestNormalizer]:
    if request_model_key == "memory_extraction_job":
        return (
            MemoryExtractionJobRequest,
            _memory_extraction_request_normalizer,
        )
    return ConversationRequest, _default_request_normalizer


def _factory_for_runtime_kind(
    runtime_kind: str,
    *,
    agent_id: str,
) -> AgentFactory:
    if runtime_kind == "supervisor":
        return _create_supervisor_registered

    async def _factory(**kwargs):
        return await _create_configured_registered_agent(
            **kwargs,
            agent_id=agent_id,
        )

    return _factory


def _registered_agent_from_source(source: Any) -> RegisteredAgent:
    request_model, normalizer = _request_model_for_key(
        source.request_model_key
    )
    return RegisteredAgent(
        agent_id=source.agent_id,
        display_name=source.name,
        description=source.description,
        factory=_factory_for_runtime_kind(
            source.runtime_kind,
            agent_id=source.agent_id,
        ),
        message_name=source.message_name,
        request_model=request_model,
        structured_response_key=source.structured_response_key,
        request_normalizer=normalizer,
        structured_response_source_key=source.structured_response_source_key,
        structured_response_default=source.structured_response_default,
        allow_background_run=source.allow_background_run,
        show_in_supervisor=source.show_in_supervisor,
        meta=dict(getattr(source, "meta", {}) or {}),
    )


def _build_registered_agents_map() -> dict[str, RegisteredAgent]:
    from services.agents import (
        initialize_agent_definition_cache,
        list_agent_runtime_definitions,
    )

    runtime_definitions = list_agent_runtime_definitions()
    if not runtime_definitions:
        snapshot = initialize_agent_definition_cache()
        runtime_definitions = list(snapshot.agents)
    return {
        agent.agent_id: _registered_agent_from_source(agent)
        for agent in runtime_definitions
    }


class _RegisteredAgentMapping(Mapping[str, RegisteredAgent]):
    def __getitem__(self, key: str) -> RegisteredAgent:
        return _build_registered_agents_map()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(_build_registered_agents_map())

    def __len__(self) -> int:
        return len(_build_registered_agents_map())

    def values(self):
        return _build_registered_agents_map().values()

    def items(self):
        return _build_registered_agents_map().items()

    def get(self, key: str, default=None):
        return _build_registered_agents_map().get(key, default)


REGISTERED_AGENTS: Mapping[str, RegisteredAgent] = _RegisteredAgentMapping()


def get_registered_agent(agent_id: str | None) -> RegisteredAgent:
    resolved_agent_id = agent_id or "supervisor"
    registered_agents = _build_registered_agents_map()
    try:
        return registered_agents[resolved_agent_id]
    except KeyError as exc:
        available_ids = ", ".join(sorted(registered_agents))
        raise ValueError(
            "Unknown agent_id "
            f"'{resolved_agent_id}'. Available agents: {available_ids}"
        ) from exc


def list_registered_agents() -> list[dict[str, str]]:
    registered_agents = _build_registered_agents_map()
    return [
        {
            "agent_id": agent.agent_id,
            "display_name": agent.display_name,
            "description": agent.description,
            "request_model": agent.request_model.__name__,
        }
        for agent in registered_agents.values()
    ]


def list_supervisor_subagents() -> list[RegisteredAgent]:
    registered_agents = _build_registered_agents_map()
    return [
        agent
        for agent in registered_agents.values()
        if agent.agent_id != "supervisor" and agent.show_in_supervisor
    ]


def build_supervisor_delegate_prompt_section() -> str:
    return "\n".join(
        f"- {agent.description} -> {agent.agent_id}"
        for agent in list_supervisor_subagents()
    )


def build_supervisor_agent_descriptions_section() -> str:
    return "\n".join(
        f"- **{agent.agent_id}**: {agent.description}"
        for agent in list_supervisor_subagents()
    )
