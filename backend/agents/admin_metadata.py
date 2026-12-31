from __future__ import annotations

import logging
from typing import Any, Optional

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agents.registry import RegisteredAgent, list_registered_agents, get_registered_agent
from agents.sub_agents import (
    get_supervisor_delegation_tool,
    list_agent_local_tools,
)
from agents.supervisor import get_supervisor_tools
from services import rbac_service
from utils.dependencies import APIAuthenticatedUser

logger = logging.getLogger(__name__)


class AgentToolMetadata(BaseModel):
    name: str
    description: str = ""


class AgentMcpToolGroup(BaseModel):
    server_name: str
    tools: list[AgentToolMetadata] = Field(default_factory=list)


class AgentInventoryItem(BaseModel):
    agent_id: str
    display_name: str
    description: str
    request_model: str
    show_in_supervisor: bool
    allow_background_run: bool
    delegation_tool: AgentToolMetadata | None = None
    local_tools: list[AgentToolMetadata] = Field(default_factory=list)
    mcp_tool_groups: list[AgentMcpToolGroup] = Field(default_factory=list)


class AdminAgentInventoryPayload(BaseModel):
    agents: list[AgentInventoryItem]
    total_count: int
    supervisor_visible_count: int


def _tool_metadata(tool_obj: Any) -> AgentToolMetadata:
    name = getattr(tool_obj, "name", None) or getattr(tool_obj, "__name__", "unknown_tool")
    description = getattr(tool_obj, "description", None) or ""
    return AgentToolMetadata(name=name, description=description)


def _sorted_tool_metadata(tool_objs: list[Any]) -> list[AgentToolMetadata]:
    tool_entries = [_tool_metadata(tool_obj) for tool_obj in tool_objs]
    return sorted(tool_entries, key=lambda item: item.name.lower())


def _delegation_tool_for_agent(agent_id: str) -> Any | None:
    try:
        agent_registration = get_registered_agent(agent_id)
    except ValueError:
        return None
    if agent_id == "supervisor" or not agent_registration.show_in_supervisor:
        return None
    return get_supervisor_delegation_tool(
        agent_id,
        description=f"{agent_registration.display_name}: {agent_registration.description}",
    )


def _agent_is_visible_to_user(
    agent_registration: RegisteredAgent,
    current_user: APIAuthenticatedUser,
    *,
    db: Optional[Session] = None,
    workspace_id: Optional[str] = None,
) -> bool:
    if (
        rbac_service.agent_requires_internal_access(agent_registration.agent_id)
        and not current_user.is_admin
        and not rbac_service.user_can_access_internal_agent(current_user.email)
    ):
        return False
    if rbac_service.agent_requires_restricted_permission(agent_registration.agent_id):
        if db is None or not workspace_id:
            return False
        return rbac_service.user_has_permission(
            db,
            current_user.user_id,
            workspace_id,
            "agent",
            "invoke_restricted",
            actor_email=current_user.email,
        )
    return True




def _local_tools_for_agent(agent_id: str) -> list[AgentToolMetadata]:
    if agent_id == "supervisor":
        return _sorted_tool_metadata(get_supervisor_tools())
    return _sorted_tool_metadata(list_agent_local_tools(agent_id))


async def build_admin_agent_inventory(
    current_user: APIAuthenticatedUser,
    *,
    db: Optional[Session] = None,
    workspace_id: Optional[str] = None,
) -> AdminAgentInventoryPayload:
    agents: list[AgentInventoryItem] = []

    for agent_summary in list_registered_agents():
        agent_registration = get_registered_agent(agent_summary["agent_id"])
        if not _agent_is_visible_to_user(
            agent_registration,
            current_user,
            db=db,
            workspace_id=workspace_id,
        ):
            continue

        delegation_tool = _delegation_tool_for_agent(agent_registration.agent_id)
        agents.append(
            AgentInventoryItem(
                agent_id=agent_registration.agent_id,
                display_name=agent_registration.display_name,
                description=agent_registration.description,
                request_model=agent_registration.request_model.__name__,
                show_in_supervisor=(
                    agent_registration.agent_id != "supervisor"
                    and agent_registration.show_in_supervisor
                ),
                allow_background_run=agent_registration.allow_background_run,
                delegation_tool=(
                    _tool_metadata(delegation_tool) if delegation_tool is not None else None
                ),
                local_tools=_local_tools_for_agent(agent_registration.agent_id),
                mcp_tool_groups=[],
            )
        )

    return AdminAgentInventoryPayload(
        agents=agents,
        total_count=len(agents),
        supervisor_visible_count=sum(1 for agent in agents if agent.show_in_supervisor),
    )
