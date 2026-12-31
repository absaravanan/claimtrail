from langchain.agents import create_agent

from endpoints.schemas import StreamState, ContextSchema
from utils.models import chat_model
from agents.agent_middleware import build_default_agent_middleware

from agents.registry import (
    list_supervisor_subagents,
)
from agents.sub_agents import (
    get_supervisor_delegation_tool,
    list_agent_local_tools,
)

from services.agents import get_agent_runtime_definition, render_agent_prompt
from services.skills import append_skill_prompt_section


def get_supervisor_tools():
    base_tools = list_agent_local_tools("supervisor")
    delegation_tools = [
        get_supervisor_delegation_tool(
            agent.agent_id,
            description=f"{agent.display_name}: {agent.description}",
        )
        for agent in list_supervisor_subagents()
    ]
    return base_tools + delegation_tools


def create_supervisor(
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
    definition = get_agent_runtime_definition("supervisor")
    if definition is None:
        raise ValueError("Agent definition 'supervisor' was not found")
    system_prompt = append_skill_prompt_section(
        render_agent_prompt("supervisor", definition.prompt),
        skill_definitions or [],
        default_skill_ids or [],
        workspace_id=workspace_id,
        user_id=user_id,
        request_id=request_id,
        conversation_id=conversation_id,
        autonomy=autonomy,
        current_agent_id="supervisor",
        include_knowledge_search=False,
    )
    from utils.models import DEFAULT_MODEL
    model = chat_model(llm_model or DEFAULT_MODEL)
    return create_agent(
        model=model,
        tools=get_supervisor_tools(),
        system_prompt=system_prompt,
        state_schema=StreamState,
        middleware=build_default_agent_middleware(model),
        context_schema=ContextSchema,
        checkpointer=checkpointer,
        name="supervisor",
    )
