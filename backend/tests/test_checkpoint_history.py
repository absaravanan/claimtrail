import asyncio
from types import SimpleNamespace

from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    RemoveMessage,
    ToolMessage,
)
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from agents import sub_agents
from services import checkpoint_history
from services import message_queue as message_queue_module


def test_sanitize_tool_call_history_drops_partial_blocks_and_orphans():
    messages = [
        HumanMessage(content="start", id="human-1"),
        AIMessage(
            content="Calling tools",
            id="ai-1",
            tool_calls=[
                {"id": "call-a", "name": "tool_a", "args": {}},
                {"id": "call-b", "name": "tool_b", "args": {}},
            ],
        ),
        ToolMessage(content="done a", tool_call_id="call-a", id="tool-a"),
        ToolMessage(
            content="orphan",
            tool_call_id="other-call",
            id="tool-orphan",
        ),
    ]

    sanitized, changed = checkpoint_history.sanitize_tool_call_history(
        messages
    )

    assert changed is True
    assert len(sanitized) == 2
    assert sanitized[0] == HumanMessage(content="start", id="human-1")
    assert isinstance(sanitized[1], AIMessage)
    assert sanitized[1].content == "Calling tools"
    assert sanitized[1].tool_calls == []


def test_filter_conversation_messages_uses_bidirectional_sanitizer():
    messages = [
        AIMessage(
            content="Calling tool",
            id="ai-1",
            tool_calls=[{"id": "call-a", "name": "tool_a", "args": {}}],
        ),
        ToolMessage(content="stale", tool_call_id="call-a", id="tool-a"),
    ]

    filtered = sub_agents._filter_conversation_messages(messages[:-1])
    assert len(filtered) == 1
    assert isinstance(filtered[0], AIMessage)
    assert filtered[0].content == "Calling tool"
    assert filtered[0].tool_calls == []


def test_sanitize_conversation_checkpoint_history_updates_changed_namespaces(
    monkeypatch,
):
    updates: list[tuple[str, dict]] = []

    states = {
        "": SimpleNamespace(
            values={
                "messages": [
                    AIMessage(
                        content="Need tool",
                        id="ai-root",
                        tool_calls=[
                            {
                                "id": "call-root",
                                "name": "root_tool",
                                "args": {},
                            }
                        ],
                    )
                ]
            }
        ),
        "browser_agent": SimpleNamespace(
            values={
                "messages": [
                    ToolMessage(
                        content="orphan result",
                        tool_call_id="missing-call",
                        id="tool-browser",
                    )
                ]
            }
        ),
    }

    class FakeGraph:
        async def aget_state(self, config):
            return states[config["configurable"].get("checkpoint_ns", "")]

        async def aupdate_state(self, config, values, as_node=None):
            updates.append(
                (config["configurable"].get("checkpoint_ns", ""), values)
            )

    class FakeCheckpointerContext:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def setup(self):
            return None

    class FakeSession:
        def query(self, _model):
            return self

        def filter(self, *_args, **_kwargs):
            return self

        def first(self):
            return SimpleNamespace(meta={"agent_id": "supervisor"})

        def close(self):
            return None

    monkeypatch.setattr(
        checkpoint_history,
        "SessionLocal",
        lambda: FakeSession(),
    )
    monkeypatch.setattr(
        checkpoint_history.AsyncPostgresSaver,
        "from_conn_string",
        lambda _dsn: FakeCheckpointerContext(),
    )
    monkeypatch.setattr(
        checkpoint_history,
        "get_registered_agent",
        lambda _agent_id: SimpleNamespace(
            agent_id="supervisor",
            factory=lambda **_kwargs: FakeGraph(),
        ),
    )
    monkeypatch.setattr(
        checkpoint_history,
        "resolve_agent_skill_definitions",
        lambda **_kwargs: ([], []),
    )

    sanitized_namespaces = asyncio.run(
        checkpoint_history.sanitize_conversation_checkpoint_history(
            conversation_id="conv-1",
            workspace_id="ws-1",
            user_id="user-1",
            checkpoint_namespaces=("", "browser_agent"),
        )
    )

    assert sanitized_namespaces == ["", "browser_agent"]
    assert updates[0][0] == ""
    assert isinstance(updates[0][1]["messages"][0], RemoveMessage)
    assert updates[0][1]["messages"][0].id == REMOVE_ALL_MESSAGES
    assert updates[1][0] == "browser_agent"
    assert updates[1][1]["messages"] == [RemoveMessage(id=REMOVE_ALL_MESSAGES)]


def test_sanitize_conversation_checkpoint_history_skips_missing_subgraph(
    monkeypatch,
):
    updates: list[tuple[str, dict]] = []

    class FakeGraph:
        async def aget_state(self, config):
            checkpoint_ns = config["configurable"].get("checkpoint_ns", "")
            if checkpoint_ns == "browser_agent":
                raise ValueError("Subgraph browser_agent not found")
            return SimpleNamespace(
                values={
                    "messages": [
                        AIMessage(
                            content="Need tool",
                            id="ai-root",
                            tool_calls=[
                                {
                                    "id": "call-root",
                                    "name": "root_tool",
                                    "args": {},
                                }
                            ],
                        )
                    ]
                }
            )

        async def aupdate_state(self, config, values, as_node=None):
            updates.append(
                (config["configurable"].get("checkpoint_ns", ""), values)
            )

    class FakeCheckpointerContext:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def setup(self):
            return None

    class FakeSession:
        def query(self, _model):
            return self

        def filter(self, *_args, **_kwargs):
            return self

        def first(self):
            return SimpleNamespace(meta={"agent_id": "supervisor"})

        def close(self):
            return None

    monkeypatch.setattr(
        checkpoint_history, "SessionLocal", lambda: FakeSession()
    )
    monkeypatch.setattr(
        checkpoint_history.AsyncPostgresSaver,
        "from_conn_string",
        lambda _dsn: FakeCheckpointerContext(),
    )
    monkeypatch.setattr(
        checkpoint_history,
        "get_registered_agent",
        lambda _agent_id: SimpleNamespace(
            agent_id="supervisor",
            factory=lambda **_kwargs: FakeGraph(),
        ),
    )
    monkeypatch.setattr(
        checkpoint_history,
        "resolve_agent_skill_definitions",
        lambda **_kwargs: ([], []),
    )

    sanitized_namespaces = asyncio.run(
        checkpoint_history.sanitize_conversation_checkpoint_history(
            conversation_id="conv-1",
            workspace_id="ws-1",
            user_id="user-1",
            checkpoint_namespaces=("", "browser_agent"),
        )
    )

    assert sanitized_namespaces == [""]
    assert len(updates) == 1
    assert updates[0][0] == ""


def test_call_ai_service_sanitizes_before_non_resume_only(monkeypatch):
    calls: list[tuple] = []

    async def fake_sanitize_conversation_checkpoint_history(**kwargs):
        calls.append(("sanitize", kwargs))
        return []

    async def fake_process_completion_internal(*_args, **_kwargs):
        return [], set()

    monkeypatch.setattr(
        checkpoint_history,
        "sanitize_conversation_checkpoint_history",
        fake_sanitize_conversation_checkpoint_history,
    )
    monkeypatch.setattr(
        message_queue_module,
        "ConversationRequest",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )
    monkeypatch.setattr(
        __import__(
            "endpoints.agents",
            fromlist=["process_completion_internal"],
        ),
        "process_completion_internal",
        fake_process_completion_internal,
    )

    request_data = {
        "conversation_id": "conv-1",
        "workspace_id": "ws-1",
        "user_message": "hello",
        "request_id": "req-1",
        "meta": {
            "agent_id": "supervisor",
            "user_id": "user-1",
            "resume": False,
            "user_email": "user@example.com",
        },
    }

    asyncio.run(
        message_queue_module.MessageQueueService()._call_ai_service(
            request_data
        )
    )
    assert calls == [
        (
            "sanitize",
            {
                "conversation_id": "conv-1",
                "workspace_id": "ws-1",
                "user_id": "user-1",
                "checkpoint_namespaces": ("", "browser_agent"),
            },
        )
    ]

    calls.clear()
    request_data["meta"]["resume"] = True
    asyncio.run(
        message_queue_module.MessageQueueService()._call_ai_service(
            request_data
        )
    )
    assert calls == []
