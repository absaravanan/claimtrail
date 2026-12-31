import asyncio
from types import SimpleNamespace

import endpoints.agents as agent_endpoints
from endpoints.agents import (
    _ProcessCompletionState,
    _handle_agent_message,
    _handle_message_stream_chunk,
    _run_streaming_guardrail_monitor,
)
from langchain_core.messages import AIMessageChunk
from utils.response_text import extract_final_reply_text
from services.guardrails import GuardrailDecision


def test_handle_message_stream_chunk_stops_after_block(monkeypatch):
    emitted_events = []
    state = _ProcessCompletionState(guardrail_blocked=True)

    async def fake_send_to_conversation(*args, **kwargs):
        emitted_events.append((args, kwargs))
        return 1

    monkeypatch.setattr(
        agent_endpoints,
        "streaming_guardrails_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        agent_endpoints.sse_manager,
        "send_to_conversation",
        fake_send_to_conversation,
    )

    asyncio.run(
        _handle_message_stream_chunk(
            state,
            (AIMessageChunk(content="unsafe chunk"), {}),
            namespace=None,
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert emitted_events == []
    assert state.accumulated_response_tokens == "unsafe chunk"
    assert state.guardrail_output_text == "unsafe chunk"


def test_handle_agent_message_emits_override_on_block(monkeypatch):
    emitted_messages = []
    emitted_events = []
    state = _ProcessCompletionState(
        accumulated_response_tokens="blocked response"
    )

    async def fake_append_emit_and_save_message(*args, **kwargs):
        emitted_messages.append(kwargs)
        return {
            "content": kwargs["content"],
            "message_db_id": "msg-1",
            "additional_kwargs": kwargs.get("additional_kwargs"),
        }

    async def fake_send_to_conversation(*args, **kwargs):
        emitted_events.append((args, kwargs))
        return 1

    monkeypatch.setattr(
        agent_endpoints,
        "streaming_guardrails_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        agent_endpoints,
        "evaluate_output_text",
        lambda _content: GuardrailDecision(
            action="blocked",
            category="harmful_instructions",
            policy_id="harmful_explosive_instructions",
            matched_text="blocked response",
            override_text="I can't continue showing this output.",
        ),
    )
    monkeypatch.setattr(
        agent_endpoints,
        "_append_emit_and_save_message",
        fake_append_emit_and_save_message,
    )
    monkeypatch.setattr(
        agent_endpoints.sse_manager,
        "send_to_conversation",
        fake_send_to_conversation,
    )

    asyncio.run(
        _handle_agent_message(
            state,
            latest_message=SimpleNamespace(id="msg-1", name="supervisor"),
            content="blocked response",
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert state.guardrail_blocked is True
    assert state.guardrail_override_sent is True
    assert len(emitted_messages) == 1
    assert (
        emitted_messages[0]["content"]
        == "I can't continue showing this output."
    )
    assert (
        emitted_messages[0]["additional_kwargs"]["guardrail_override"]
        is True
    )
    assert emitted_events[0][0][1]["type"] == "guardrail_blocked"


def test_streaming_guardrail_monitor_blocks_and_overrides(monkeypatch):
    emitted_messages = []
    emitted_events = []
    state = _ProcessCompletionState(
        guardrail_output_text="unsafe content"
    )

    async def fake_append_emit_and_save_message(*args, **kwargs):
        emitted_messages.append(kwargs)
        return {
            "content": kwargs["content"],
            "message_db_id": "msg-1",
            "additional_kwargs": kwargs.get("additional_kwargs"),
        }

    async def fake_send_to_conversation(*args, **kwargs):
        emitted_events.append((args, kwargs))
        return 1

    monkeypatch.setattr(
        agent_endpoints,
        "evaluate_output_text",
        lambda _content: GuardrailDecision(
            action="blocked",
            category="secret",
            policy_id="openai_api_key",
            matched_text="sk-test",
            override_text="I can't continue showing this output.",
        ),
    )
    monkeypatch.setattr(
        agent_endpoints,
        "_append_emit_and_save_message",
        fake_append_emit_and_save_message,
    )
    monkeypatch.setattr(
        agent_endpoints.sse_manager,
        "send_to_conversation",
        fake_send_to_conversation,
    )

    asyncio.run(
        _run_streaming_guardrail_monitor(
            state,
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert state.guardrail_blocked is True
    assert state.guardrail_override_sent is True
    assert len(emitted_messages) == 1
    assert (
        emitted_messages[0]["additional_kwargs"]["policy_id"]
        == "openai_api_key"
    )
    assert emitted_events[0][0][1]["type"] == "guardrail_blocked"


def test_extract_final_reply_text_prefers_guardrail_override():
    messages = [
        {
            "type": "message",
            "role": "assistant",
            "content": "Raw partial answer",
            "additional_kwargs": None,
        },
        {
            "type": "message",
            "role": "assistant",
            "content": "I can't continue showing this output.",
            "additional_kwargs": {"guardrail_override": True},
        },
        {
            "type": "message",
            "role": "assistant",
            "content": "Browser session recording",
            "additional_kwargs": {
                "ui_components": {
                    "name": "video_output_display_ui_component"
                }
            },
        },
    ]

    assert (
        extract_final_reply_text(messages)
        == "I can't continue showing this output."
    )

