import inspect
import uuid
from typing import Optional

from langchain_core.messages import RemoveMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from agents.registry import get_registered_agent
from cruds.db import Conversations, SessionLocal
from settings import DATABASE_URL, DEFAULT_RECURSION_LIMIT
from services.skills import resolve_agent_skill_definitions
from utils.message_history import sanitize_tool_call_history


async def sanitize_conversation_checkpoint_history(
    *,
    conversation_id: str,
    workspace_id: Optional[str],
    user_id: Optional[str],
    checkpoint_namespaces: tuple[str, ...] = ("",),
) -> list[str]:
    db = SessionLocal()
    try:
        conversation = (
            db.query(Conversations)
            .filter(Conversations.conversation_id == conversation_id)
            .first()
        )
        agent_id = ((conversation.meta or {}) if conversation else {}).get(
            "agent_id"
        ) or "supervisor"
    finally:
        db.close()

    agent_registration = get_registered_agent(agent_id)
    skill_definitions, default_skill_ids = resolve_agent_skill_definitions(
        workspace_id=workspace_id,
        user_id=user_id,
        agent_id=agent_registration.agent_id,
    )

    async with AsyncPostgresSaver.from_conn_string(
        DATABASE_URL
    ) as checkpointer:
        await checkpointer.setup()
        compiled_graph = agent_registration.factory(
            user_id=user_id,
            workspace_id=workspace_id,
            checkpointer=checkpointer,
            llm_model=None,
            skill_definitions=skill_definitions,
            default_skill_ids=default_skill_ids,
            request_id=uuid.uuid4().hex,
            conversation_id=conversation_id,
            autonomy=3,
        )
        if inspect.isawaitable(compiled_graph):
            compiled_graph = await compiled_graph

        sanitized_namespaces: list[str] = []
        for checkpoint_ns in checkpoint_namespaces:
            config = {
                "configurable": {
                    "thread_id": conversation_id,
                    "checkpoint_id": None,
                    **(
                        {"checkpoint_ns": checkpoint_ns}
                        if checkpoint_ns
                        else {}
                    ),
                },
                "recursion_limit": DEFAULT_RECURSION_LIMIT,
                "run_id": uuid.uuid4().hex,
            }
            try:
                state = await compiled_graph.aget_state(config)
            except ValueError as exc:
                if checkpoint_ns and str(exc) == f"Subgraph {checkpoint_ns} not found":
                    continue
                raise
            if not state or not isinstance(state.values, dict):
                continue
            messages = state.values.get("messages")
            if not isinstance(messages, list):
                continue

            sanitized_messages, changed = sanitize_tool_call_history(messages)
            if not changed:
                continue

            await compiled_graph.aupdate_state(
                config,
                {
                    "messages": [
                        RemoveMessage(id=REMOVE_ALL_MESSAGES),
                        *sanitized_messages,
                    ]
                },
                as_node="model",
            )
            sanitized_namespaces.append(checkpoint_ns)

        return sanitized_namespaces
