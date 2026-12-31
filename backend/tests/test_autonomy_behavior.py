from __future__ import annotations

from types import SimpleNamespace

import pytest

import agents.sub_agents as sub_agents
from agents.supervisor import get_supervisor_tools
from endpoints import agents
from endpoints.schemas import (
    ChatMessage,
    ContextSchema,
    ConversationRequest,
    MessageRole,
)
from services.message_queue import MessageQueueService
from settings import DEFAULT_AGENT_MODEL
from tools.conversation_plan import _review_plan_with_user
from tools.ui_components import ask_user_input


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_build_stream_context_preserves_autonomy() -> None:
    data = ConversationRequest(
        model=DEFAULT_AGENT_MODEL,
        messages=[ChatMessage(role=MessageRole.user, content="help")],
        workspace_id="ws-1",
        user_id="user-1",
        autonomy=5,
    )

    context = agents._build_stream_context(
        data,
        request_id="req-1",
        conversation_id="conv-1",
        current_agent_id="supervisor",
    )

    assert context.autonomy == 5


@pytest.mark.anyio
async def test_call_ai_service_reconstructs_autonomy(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _fake_process_completion_internal(
        data: ConversationRequest,
        conversation_id: str | None = None,
        request_id_param: str | None = None,
    ):
        captured["autonomy"] = data.autonomy
        captured["conversation_id"] = conversation_id
        captured["request_id"] = request_id_param
        return [], set()

    monkeypatch.setattr(
        "endpoints.agents.process_completion_internal",
        _fake_process_completion_internal,
    )

    service = MessageQueueService()
    await service._call_ai_service(
        {
            "request_id": "req-1",
            "conversation_id": "conv-1",
            "workspace_id": "ws-1",
            "user_message": "help",
            "meta": {
                "agent_id": "supervisor",
                "user_id": "user-1",
                "autonomy": 5,
            },
        }
    )

    assert captured == {
        "autonomy": 5,
        "conversation_id": "conv-1",
        "request_id": "req-1",
    }


@pytest.mark.anyio
async def test_process_single_request_accepts_structured_response_tuple(
    monkeypatch,
) -> None:
    saved: dict[str, object] = {}

    async def _fake_is_request_cancelled(_request_id: str) -> bool:
        return False

    async def _fake_call_ai_service(_request_data):
        return (
            [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": '{"status":"SUCCESS"}',
                }
            ],
            {"msg-1"},
            {"result": {"status": "SUCCESS"}},
        )

    async def _fake_save_ai_response(
        request_data,
        messages,
        saved_message_ids,
    ):
        saved["request_id"] = request_data["request_id"]
        saved["messages"] = messages
        saved["saved_message_ids"] = saved_message_ids
        return "ok"

    async def _noop(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        "services.agent_jobs.dispatch_trigger_event",
        lambda *_args, **_kwargs: None,
    )

    service = MessageQueueService()
    monkeypatch.setattr(
        service,
        "is_request_cancelled",
        _fake_is_request_cancelled,
    )
    monkeypatch.setattr(service, "_call_ai_service", _fake_call_ai_service)
    monkeypatch.setattr(service, "_save_ai_response", _fake_save_ai_response)
    monkeypatch.setattr(service, "_update_request_status", _noop)
    monkeypatch.setattr(service, "_mark_conversation_unread", _noop)
    monkeypatch.setattr(service, "_maybe_post_final_response_callback", _noop)

    await service._process_single_request(
        {
            "request_id": "req-1",
            "conversation_id": "conv-1",
            "workspace_id": "ws-1",
            "meta": {"agent_id": "background_helper_agent"},
        }
    )

    assert saved == {
        "request_id": "req-1",
        "messages": [
            {
                "type": "message",
                "role": "assistant",
                "content": '{"status":"SUCCESS"}',
            }
        ],
        "saved_message_ids": {"msg-1"},
    }




def test_ask_user_input_skips_in_fully_autonomous_mode() -> None:
    runtime = SimpleNamespace(
        context=SimpleNamespace(autonomy=5),
        stream_writer=lambda payload: payload,
    )
    tool_fn = getattr(ask_user_input, "func", None)

    assert tool_fn is not None

    result = tool_fn(
        tool_call_id="tool-1",
        runtime=runtime,
        title="Need input",
        fields=[{"id": "answer", "type": "text", "label": "Answer"}],
    )

    assert result["status"] == "skipped"
    assert "autonomy=5" in result["reason"]


def test_review_plan_auto_approves_in_fully_autonomous_mode() -> None:
    runtime = SimpleNamespace(
        context=SimpleNamespace(autonomy=5),
        stream_writer=lambda payload: payload,
    )

    result = _review_plan_with_user(
        tool_call_id="tool-1",
        runtime=runtime,
        plan={"items": []},
        approval_title="Review plan",
        approval_description="Please confirm",
    )

    assert result == {
        "approval": "approved",
        "feedback": "Auto-approved (fully autonomous mode)",
    }


def test_supervisor_still_registers_user_input_tool() -> None:
    tool_names = [getattr(tool, "name", "") for tool in get_supervisor_tools()]

    assert "ask_user_input" in tool_names
