import asyncio
import json
from types import SimpleNamespace

import endpoints.agents as agent_endpoints
from endpoints.agents import (
    _build_sub_agent_reasoning_event,
    _extract_sub_agent_namespace_from_reasoning_content,
    _emit_sub_agent_transition,
    _handle_custom_stream_chunk,
    _load_last_persisted_sub_agent_namespace,
    _ProcessCompletionState,
    _is_internal_context_artifact,
    _resolve_sub_agent_namespace,
    _should_suppress_visible_message,
)
from services.agent_invocation import build_invocation_thread_id
from services.message_queue import _should_include_workspace_message


def test_internal_context_artifact_detects_model_set_context_block():
    content = """# Model Set Context

1. [2024-11-06]. The user's name is <PRIVATE_PERSON>.
2. [2024-11-06]. <PRIVATE_PERSON> is interested in cycling and reading books.
"""

    assert _is_internal_context_artifact(content) is True


def test_should_suppress_visible_message_only_blocks_assistant_artifacts():
    leaked_content = "# Model Set Context\n\n1. [2024-11-06]. Stored memory."

    assert (
        _should_suppress_visible_message(
            role="assistant",
            message_type="message",
            content=leaked_content,
        )
        is True
    )
    assert (
        _should_suppress_visible_message(
            role="assistant",
            message_type="reasoning",
            content=leaked_content,
        )
        is True
    )
    assert (
        _should_suppress_visible_message(
            role="user",
            message_type="message",
            content=leaked_content,
        )
        is False
    )
    assert (
        _should_suppress_visible_message(
            role="assistant",
            message_type="message",
            content="Hi there!",
        )
        is False
    )


def test_should_include_workspace_message_rejects_orphans():
    valid_request_ids = {"req-1", "req-2"}

    assert (
        _should_include_workspace_message("req-1", valid_request_ids) is True
    )
    assert (
        _should_include_workspace_message(
            "req-missing", valid_request_ids
        )
        is False
    )
    assert _should_include_workspace_message(None, valid_request_ids) is False


def test_build_invocation_thread_id_isolates_background_jobs():
    assert (
        build_invocation_thread_id(
            "memory_extraction_agent",
            "conv-123",
            background=False,
        )
        == "conv-123"
    )

    background_thread_id = build_invocation_thread_id(
        "memory_extraction_agent",
        "conv-123",
        background=True,
    )

    assert background_thread_id is not None
    assert background_thread_id.startswith("bg-memory_extraction_agent-")
    assert background_thread_id != "conv-123"






def test_resolve_sub_agent_namespace_ignores_tools_only_path():
    assert _resolve_sub_agent_namespace(("tools:abc123",)) is None






def test_emit_sub_agent_transition_deduplicates_active_namespace(monkeypatch):
    emitted_messages = []
    state = _ProcessCompletionState()

    async def fake_append_emit_and_save_message(*args, **kwargs):
        emitted_messages.append(kwargs["content"])
        return {"content": kwargs["content"]}

    monkeypatch.setattr(
        agent_endpoints,
        "_append_emit_and_save_message",
        fake_append_emit_and_save_message,
    )


    asyncio.run(
        _emit_sub_agent_transition(
            state,
            namespace=None,
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert [json.loads(message)["event"] for message in emitted_messages] == [
        "sub_agent",
    ]
    assert len(state.trace_events) == 1



