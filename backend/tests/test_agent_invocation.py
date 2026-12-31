import asyncio
from types import SimpleNamespace

import pytest

from endpoints.schemas import StructuredOutputResponseFormat
from services import agent_invocation


@pytest.fixture(autouse=True)
def _disable_token_credit_preflight(monkeypatch):
    monkeypatch.setattr(
        agent_invocation,
        "assert_user_has_credit",
        lambda _user_id: None,
    )


def test_invoke_registered_agent_persists_background_automation_requests(
    monkeypatch,
):
    persisted_calls = []
    finalized_calls = []

    request_payload = SimpleNamespace(
        workspace_id="ws-1",
        user_id="user-1",
        customer_id=None,
        schema_name=None,
        kind="automation",
        resume=False,
        resume_values=None,
        resume_message=None,
        autonomy=5,
        enc_token=None,
        llm_model="claimtrail",
        user_email="user@example.com",
    )
    agent_registration = SimpleNamespace(
        agent_id="bug_report_agent",
        allow_background_run=False,
        meta={},
    )

    monkeypatch.setattr(
        agent_invocation,
        "validate_and_normalize_agent_request",
        lambda _agent_id, _data: (agent_registration, request_payload),
    )
    monkeypatch.setattr(
        agent_invocation,
        "build_invocation_thread_id",
        lambda *_args, **_kwargs: "bg-bug_report_agent-1",
    )
    monkeypatch.setattr(
        agent_invocation,
        "_ensure_invoke_persistence",
        lambda **kwargs: persisted_calls.append(kwargs),
    )
    monkeypatch.setattr(
        agent_invocation,
        "_finalize_invoke_request",
        lambda request_id, **kwargs: finalized_calls.append(
            {"request_id": request_id, **kwargs}
        ),
    )

    async def fake_process_completion_internal(*_args, **_kwargs):
        return (
            [{"role": "assistant", "content": "ok"}],
            set(),
            {"result": {"status": "SUCCESS"}},
        )

    monkeypatch.setattr(
        __import__(
            "endpoints.agents",
            fromlist=["process_completion_internal"],
        ),
        "process_completion_internal",
        fake_process_completion_internal,
    )

    result = asyncio.run(
        agent_invocation.invoke_registered_agent(
            "bug_report_agent",
            {},
            background=True,
            allow_background_override=True,
        )
    )

    assert result.messages == [{"role": "assistant", "content": "ok"}]
    assert result.structured_response == {"result": {"status": "SUCCESS"}}
    assert len(persisted_calls) == 1
    assert persisted_calls[0]["agent_id"] == "bug_report_agent"
    assert persisted_calls[0]["conversation_id"] == "bg-bug_report_agent-1"
    assert persisted_calls[0]["hide_from_conversation_list"] is False
    assert len(finalized_calls) == 1
    assert finalized_calls[0]["request_id"] == persisted_calls[0]["request_id"]
    assert finalized_calls[0]["conversation_id"] == "bg-bug_report_agent-1"
    assert finalized_calls[0]["success"] is True


def test_invoke_registered_agent_skips_persistence_for_background_triggers(
    monkeypatch,
):
    persisted_calls = []
    finalized_calls = []

    request_payload = SimpleNamespace(
        workspace_id="ws-1",
        user_id="user-1",
        customer_id=None,
        schema_name=None,
        kind="background_trigger",
        resume=False,
        resume_values=None,
        resume_message=None,
        autonomy=5,
        enc_token=None,
        llm_model="claimtrail",
        user_email="user@example.com",
    )
    agent_registration = SimpleNamespace(
        agent_id="memory_extraction_agent",
        allow_background_run=True,
        meta={},
    )

    monkeypatch.setattr(
        agent_invocation,
        "validate_and_normalize_agent_request",
        lambda _agent_id, _data: (agent_registration, request_payload),
    )
    monkeypatch.setattr(
        agent_invocation,
        "build_invocation_thread_id",
        lambda *_args, **_kwargs: "bg-memory-extraction-1",
    )
    monkeypatch.setattr(
        agent_invocation,
        "_ensure_invoke_persistence",
        lambda **kwargs: persisted_calls.append(kwargs),
    )
    monkeypatch.setattr(
        agent_invocation,
        "_finalize_invoke_request",
        lambda request_id, **kwargs: finalized_calls.append(
            {"request_id": request_id, **kwargs}
        ),
    )

    async def fake_process_completion_internal(*_args, **_kwargs):
        return (
            [{"role": "assistant", "content": "ok"}],
            set(),
            {"result": {"status": "SUCCESS"}},
        )

    monkeypatch.setattr(
        __import__(
            "endpoints.agents",
            fromlist=["process_completion_internal"],
        ),
        "process_completion_internal",
        fake_process_completion_internal,
    )

    result = asyncio.run(
        agent_invocation.invoke_registered_agent(
            "memory_extraction_agent",
            {},
            background=True,
        )
    )

    assert result.messages == [{"role": "assistant", "content": "ok"}]
    assert result.structured_response == {"result": {"status": "SUCCESS"}}
    assert persisted_calls == []
    assert finalized_calls == []


def test_invoke_registered_agent_marks_flagged_agent_conversations_hidden(
    monkeypatch,
):
    persisted_calls = []

    request_payload = SimpleNamespace(
        workspace_id="ws-1",
        user_id="user-1",
        customer_id=None,
        schema_name=None,
        kind="api",
        resume=False,
        resume_values=None,
        resume_message=None,
        autonomy=5,
        enc_token=None,
        llm_model="claimtrail",
        user_email="user@example.com",
    )
    agent_registration = SimpleNamespace(
        agent_id="background_helper_agent",
        allow_background_run=False,
        meta={"hide_from_conversation_list": True},
    )

    monkeypatch.setattr(
        agent_invocation,
        "validate_and_normalize_agent_request",
        lambda _agent_id, _data: (agent_registration, request_payload),
    )
    monkeypatch.setattr(
        agent_invocation,
        "build_invocation_thread_id",
        lambda *_args, **_kwargs: "conv-hidden-1",
    )
    monkeypatch.setattr(
        agent_invocation,
        "_ensure_invoke_persistence",
        lambda **kwargs: persisted_calls.append(kwargs),
    )
    monkeypatch.setattr(
        agent_invocation,
        "_finalize_invoke_request",
        lambda *_args, **_kwargs: None,
    )

    async def fake_process_completion_internal(*_args, **_kwargs):
        return (
            [{"role": "assistant", "content": "ok"}],
            set(),
            {"result": {"status": "SUCCESS"}},
        )

    monkeypatch.setattr(
        __import__(
            "endpoints.agents",
            fromlist=["process_completion_internal"],
        ),
        "process_completion_internal",
        fake_process_completion_internal,
    )

    result = asyncio.run(
        agent_invocation.invoke_registered_agent(
            "background_helper_agent",
            {},
        )
    )

    assert result.messages == [{"role": "assistant", "content": "ok"}]
    assert len(persisted_calls) == 1
    assert persisted_calls[0]["hide_from_conversation_list"] is True


def test_invoke_registered_agent_extracts_structured_response_from_content(
    monkeypatch,
):
    request_payload = SimpleNamespace(
        workspace_id="ws-1",
        user_id="user-1",
        customer_id=None,
        schema_name=None,
        kind="automation",
        resume=False,
        resume_values=None,
        resume_message=None,
        autonomy=5,
        enc_token=None,
        llm_model="claimtrail",
        user_email="user@example.com",
        response_format=StructuredOutputResponseFormat.model_validate(
            {
                "type": "json_schema",
                "json_schema": {
                    "name": "background_helper_result",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "status": {"type": "string"},
                            "filled_file_path": {"type": "string"},
                            "filled_filename": {"type": "string"},
                        },
                        "required": [
                            "status",
                            "filled_file_path",
                            "filled_filename",
                        ],
                        "additionalProperties": False,
                    },
                },
            }
        ),
    )
    agent_registration = SimpleNamespace(
        agent_id="background_helper_agent",
        allow_background_run=False,
        structured_response_key="result",
    )

    monkeypatch.setattr(
        agent_invocation,
        "validate_and_normalize_agent_request",
        lambda _agent_id, _data: (agent_registration, request_payload),
    )
    monkeypatch.setattr(
        agent_invocation,
        "build_invocation_thread_id",
        lambda *_args, **_kwargs: "invoke-background-helper-1",
    )
    monkeypatch.setattr(
        agent_invocation,
        "_should_persist_invoke_request",
        lambda *_args, **_kwargs: False,
    )

    async def fake_process_completion_internal(*_args, **_kwargs):
        return (
            [
                {
                    "type": "message",
                    "role": "assistant",
                    "content": (
                        "{"
                        '"status":"SUCCESS",'
                        '"filled_file_path":"/tmp/filled.xls",'
                        '"filled_filename":"filled.xls"'
                        "}"
                    ),
                }
            ],
            set(),
            {},
        )

    async def fake_extract_structured_output_from_content(
        *,
        content,
        response_format,
        llm_model=None,
        **kwargs,
    ):
        assert '"filled_file_path":"/tmp/filled.xls"' in content
        assert response_format == request_payload.response_format
        assert llm_model == "claimtrail"
        return {
            "status": "SUCCESS",
            "filled_file_path": "/tmp/filled.xls",
            "filled_filename": "filled.xls",
        }

    monkeypatch.setattr(
        __import__(
            "endpoints.agents",
            fromlist=["process_completion_internal"],
        ),
        "process_completion_internal",
        fake_process_completion_internal,
    )
    monkeypatch.setattr(
        agent_invocation,
        "extract_structured_output_from_content",
        fake_extract_structured_output_from_content,
    )

    result = asyncio.run(
        agent_invocation.invoke_registered_agent(
            "background_helper_agent",
            {},
        )
    )

    assert result.structured_response == {
        "result": {
            "status": "SUCCESS",
            "filled_file_path": "/tmp/filled.xls",
            "filled_filename": "filled.xls",
        }
    }


def test_ensure_invoke_persistence_flushes_request_before_message_insert(
    monkeypatch,
):
    class FakeQuery:
        def filter(self, *_args, **_kwargs):
            return self

        def first(self):
            return None

    class FakeSession:
        def __init__(self):
            self.request_flushed = False
            self.committed = False
            self.closed = False

        def query(self, *_args, **_kwargs):
            return FakeQuery()

        def add(self, obj):
            if isinstance(obj, agent_invocation.MessageRequests):
                self.request_flushed = False
            if isinstance(obj, agent_invocation.ConversationMessages):
                assert self.request_flushed is True

        def flush(self):
            self.request_flushed = True

        def commit(self):
            self.committed = True

        def rollback(self):
            raise AssertionError("rollback should not be called")

        def close(self):
            self.closed = True

    fake_session = FakeSession()
    monkeypatch.setattr(agent_invocation, "SessionLocal", lambda: fake_session)

    request_payload = SimpleNamespace(
        workspace_id="ws-1",
        user_id="user-1",
        customer_id=None,
        schema_name=None,
        kind="api",
        resume=False,
        resume_values=None,
        resume_message=None,
        autonomy=5,
        enc_token=None,
        llm_model="claimtrail",
        user_email="user@example.com",
        response_format=None,
        messages=[SimpleNamespace(role="user", content="process this helper task")],
    )

    agent_invocation._ensure_invoke_persistence(
        agent_id="background_helper_agent",
        request_payload=request_payload,
        conversation_id="conv-1",
        request_id="req-1",
    )

    assert fake_session.committed is True
    assert fake_session.closed is True
