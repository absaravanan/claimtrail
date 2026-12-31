import json
import logging
import uuid
from typing import Annotated, Any
from pydantic import BaseModel, Field
from langchain_core.tools import tool, InjectedToolArg
from langchain.tools import ToolRuntime
from langchain.agents import create_agent
from utils.messages import extract_text_content
from langchain_core.messages import AIMessage, HumanMessage



from services.memory_manager import extract_memories_for_request
from utils.models import DEFAULT_MODEL, chat_model

from settings import DEFAULT_RECURSION_LIMIT
from services.skills import (
    append_skill_prompt_section,
    resolve_agent_skill_definitions,
    resolve_skill_content_for_agent,
)
from cruds.db import SessionLocal
from agents.agent_middleware import build_default_agent_middleware
from agents.registry import get_registered_agent


from endpoints.schemas import StreamState
from endpoints.schemas import ContextSchema
from utils.message_history import sanitize_tool_call_history

logger = logging.getLogger(__name__)













_PROXY_AFFINITY_REUSE_BLOCK_REASONS = {
    "proxy_identity_mismatch",
    "proxy_fingerprint_mismatch",
}










class FollowupAgentResponse(BaseModel):
    suggested_questions: list[str]


class ConversationTitleResponse(BaseModel):
    title: str


class MemoryExtractionJobInput(BaseModel):
    source_request_id: str = Field(
        ...,
        description="The completed request whose trace and outputs should be analyzed for durable memory extraction.",
    )
    trigger_type: str = Field(
        default="conversation_end",
        description="Trigger type that caused the extraction run.",
    )
    trigger_ref: str | None = Field(
        default=None,
        description="Trigger reference such as the source request id or cron key.",
    )
    trigger_agent_id: str | None = Field(
        default=None,
        description="The agent that caused the trigger, when applicable.",
    )






def _filter_conversation_messages(messages):
    """Prepare supervisor message history for subagent consumption.

    Keeps only assistant/tool-call sequences that remain valid for OpenAI.
    """
    filtered, _changed = sanitize_tool_call_history(messages)
    return filtered






@tool(args_schema=MemoryExtractionJobInput, return_direct=True)
def run_memory_extraction_job(
    source_request_id: str,
    trigger_type: str = "conversation_end",
    trigger_ref: str | None = None,
    trigger_agent_id: str | None = None,
    runtime: Annotated[ToolRuntime, InjectedToolArg] = None,
) -> str:
    """Run background memory extraction for a completed request."""
    writer = runtime.stream_writer if runtime else None
    step = "Extracting memories"
    step_id = str(uuid.uuid4())
    if writer:
        writer(json.dumps({"event": "START", "message": step, "id": step_id}))

    try:
        result = extract_memories_for_request(
            source_request_id,
            trigger_type=trigger_type,
            trigger_ref=trigger_ref,
            trigger_agent_id=trigger_agent_id,
        )
        return (
            f"Processed source request {result['source_request_id']} and applied "
            f"{result['applied_memory_changes']} memory changes."
        )
    finally:
        if writer:
            writer(json.dumps({"event": "END", "message": step, "id": step_id}))












def _resolve_context_for_agent(
    context: ContextSchema,
    agent_id: str,
) -> ContextSchema:
    agent_registration = get_registered_agent(agent_id)
    skill_definitions, default_skill_ids = resolve_agent_skill_definitions(
        workspace_id=context.workspace_id,
        user_id=context.user_id,
        agent_id=agent_id,
    )
    return ContextSchema(
        user_id=context.user_id,
        workspace_id=context.workspace_id,
        user_email=context.user_email,
        request_id=context.request_id,
        conversation_id=context.conversation_id,
        autonomy=context.autonomy,
        enc_token=context.enc_token,
        current_agent_id=agent_id,
        current_agent_meta=dict(agent_registration.meta or {}),
        skill_definitions=skill_definitions,
        default_skill_ids=default_skill_ids,
        skill_contents={k: v for k, v in context.skill_contents.items() if k in {d.skill_id for d in skill_definitions}},
    )


@tool(
    "read_skill",
    description=(
        "Read the full content of a configured skill by skill_id. "
        "Use this before relying on a skill's detailed instructions."
    ),
)
def read_skill(
    skill_id: Annotated[str, Field(description="The skill_id to inspect in full.")],
    runtime: ToolRuntime[ContextSchema] = None,
):
    try:
        writer = runtime.stream_writer if runtime else None
        step = f"Reading skill {skill_id}"
        step_id = str(uuid.uuid4())
        context = runtime.context if runtime else None
        skill_contents = context.skill_contents if context else {}

        if writer:
            writer(json.dumps({"event": "START", "message": step, "id": step_id}))

        cached_content = skill_contents.get(skill_id)
        if cached_content:
            return cached_content

        db = SessionLocal()
        try:
            content = resolve_skill_content_for_agent(
                db=db,
                skill_id=skill_id,
                workspace_id=context.workspace_id if context else None,
                user_id=context.user_id if context else None,
                agent_id=(context.current_agent_id if context else None) or "supervisor",
            )
        finally:
            db.close()

        if not content:
            return f"Skill '{skill_id}' was not found or is not accessible to this agent."

        if context:
            context.skill_contents[skill_id] = content
        return content
    finally:
        if writer:
            writer(json.dumps({"event": "END", "message": step, "id": step_id}))








def _emit_sub_agent_reasoning_event(writer, agent_id: str) -> None:
    if not writer:
        return
    from endpoints.agents import _build_sub_agent_reasoning_event

    writer(_build_sub_agent_reasoning_event(agent_id))


async def create_configured_direct_agent(
    *,
    agent_id: str,
    user_id: str,
    workspace_id: str,
    checkpointer=None,
    llm_model: str | None = None,
    writer=None,
    skill_definitions=None,
    default_skill_ids=None,
    request_id: str | None = None,
    conversation_id: str | None = None,
    autonomy: int | None = None,
):
    from services.agents import (
        get_agent_local_tools as get_configured_agent_local_tools,
        get_agent_runtime_definition,
        initialize_agent_definition_cache,
        render_agent_prompt,
    )

    definition = get_agent_runtime_definition(agent_id)
    if definition is None:
        initialize_agent_definition_cache()
        definition = get_agent_runtime_definition(agent_id)
    if definition is None:
        raise ValueError(f"Agent definition '{agent_id}' was not found")

    response_format = None
    if definition.runtime_kind == "structured_followup":
        response_format = FollowupAgentResponse
    elif definition.runtime_kind == "structured_title":
        response_format = ConversationTitleResponse

    model = chat_model(llm_model or DEFAULT_MODEL)

    agent_tools = get_configured_agent_local_tools(agent_id)
    create_kwargs = {
        "model": model,
        "tools": agent_tools,
        "system_prompt": append_skill_prompt_section(
            render_agent_prompt(agent_id, definition.prompt),
            skill_definitions or [],
            default_skill_ids or [],
            workspace_id=workspace_id,
            user_id=user_id,
            request_id=request_id,
            conversation_id=conversation_id,
            autonomy=autonomy,
            current_agent_id=agent_id,
            include_knowledge_search=bool(
                (definition.meta or {}).get("include_knowledge_search", True)
            ),
        ),
        "state_schema": StreamState,
        "middleware": build_default_agent_middleware(model),
        "context_schema": ContextSchema,
        "checkpointer": checkpointer,
        "name": agent_id,
    }
    if response_format is not None:
        # Current Anthropic models support native JSON schemas, while forcing a
        # synthetic output tool (tool_choice=any/tool) is rejected by Opus 5.5.
        # Explicitly select the native strategy instead of the older model-name
        # heuristics in LangChain's automatic strategy selection.
        from langchain_anthropic import ChatAnthropic
        from langchain.agents.structured_output import ProviderStrategy
        create_kwargs["response_format"] = (
            ProviderStrategy(response_format) if isinstance(model, ChatAnthropic)
            else response_format
        )
    return create_agent(**create_kwargs)


def list_agent_local_tools(agent_id: str) -> list[Any]:
    from services.agents import get_agent_local_tools as get_configured_agent_local_tools

    return list(get_configured_agent_local_tools(agent_id))




def _build_nested_agent_config(
    runtime_config: dict | None,
    *,
    checkpoint_ns: str | None = None,
) -> dict:
    config = dict(runtime_config or {})
    if checkpoint_ns:
        configurable = dict(config.get("configurable") or {})
        configurable["checkpoint_ns"] = checkpoint_ns
        config["configurable"] = configurable
    config.setdefault("recursion_limit", DEFAULT_RECURSION_LIMIT)
    return config





























_DYNAMIC_DELEGATION_TOOLS: dict[str, Any] = {}


def get_supervisor_delegation_tool(
    agent_id: str,
    *,
    description: str | None = None,
):
    cached = _DYNAMIC_DELEGATION_TOOLS.get(agent_id)
    if cached is not None:
        return cached

    @tool(
        agent_id,
        description=description
        or f"{agent_id}: delegated specialist agent.",
    )
    async def dynamic_delegate_agent(
        task: Annotated[
            str,
            Field(
                description=(
                    "Brief delegation summary covering the user goal, important "
                    "context, and any prior findings."
                )
            ),
        ],
        runtime: ToolRuntime[ContextSchema],
    ):
        from agents.registry import get_registered_agent
        from services.agents import get_agent_runtime_definition
        from services import rbac_service

        _emit_sub_agent_reasoning_event(runtime.stream_writer, agent_id)
        delegated_context = _resolve_context_for_agent(runtime.context, agent_id)
        from services.token_credits import assert_user_has_credit

        assert_user_has_credit(delegated_context.user_id)
        registration = get_registered_agent(agent_id)
        definition = get_agent_runtime_definition(agent_id)
        if (
            definition
            and rbac_service.agent_requires_internal_access(agent_id)
            and not rbac_service.user_can_access_internal_agent(
                getattr(runtime.context, "user_email", None)
            )
        ):
            from fastapi import HTTPException

            raise HTTPException(
                status_code=403,
                detail="Not authorized to use this delegated agent.",
            )
        if definition and rbac_service.agent_requires_restricted_permission(agent_id):
            from cruds.db import SessionLocal
            from fastapi import HTTPException

            wid = delegated_context.workspace_id
            uid = delegated_context.user_id
            if not wid or not uid:
                raise HTTPException(
                    status_code=403,
                    detail="Not authorized to use this delegated agent.",
                )
            db = SessionLocal()
            try:
                ok = rbac_service.user_has_permission(
                    db,
                    uid,
                    wid,
                    "agent",
                    "invoke_restricted",
                    actor_email=getattr(runtime.context, "user_email", None),
                )
            finally:
                db.close()
            if not ok:
                raise HTTPException(
                    status_code=403,
                    detail="Not authorized to use this delegated agent.",
                )
        agent = await create_configured_direct_agent(
            agent_id=agent_id,
            user_id=delegated_context.user_id,
            workspace_id=delegated_context.workspace_id,
            writer=runtime.stream_writer,
            skill_definitions=delegated_context.skill_definitions,
            default_skill_ids=delegated_context.default_skill_ids,
            request_id=delegated_context.request_id,
            conversation_id=delegated_context.conversation_id,
            autonomy=delegated_context.autonomy,
        )
        result = await agent.ainvoke(
            {
                "messages": ([HumanMessage(content=task)]
                    if definition and (definition.meta or {}).get("context_mode") == "task"
                    else _filter_conversation_messages(runtime.state["messages"] + [AIMessage(content=task)]))
            },
            config=_build_nested_agent_config(runtime.config),
            context=delegated_context,
        )
        structured_response = (
            result.get("structured_response")
            if isinstance(result, dict)
            else None
        )
        if structured_response is not None:
            normalized = registration.normalize_structured_response(
                structured_response
            )
            formatted = registration.format_result(normalized)
            if formatted:
                return formatted
        return extract_text_content(result["messages"][-1].content)

    _DYNAMIC_DELEGATION_TOOLS[agent_id] = dynamic_delegate_agent
    return dynamic_delegate_agent
