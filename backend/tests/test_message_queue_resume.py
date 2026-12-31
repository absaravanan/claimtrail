import asyncio
from types import SimpleNamespace

from services import message_queue as message_queue_module


class _FakeQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._result


class _FakeSession:
    def __init__(self, conversation, request):
        self._conversation = conversation
        self._request = request
        self.added = []
        self.commits = 0
        self.closed = False

    def query(self, model):
        if model is message_queue_module.Conversations:
            return _FakeQuery(self._conversation)
        if model is message_queue_module.MessageRequests:
            return _FakeQuery(self._request)
        raise AssertionError(f"unexpected model: {model}")

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


def test_enqueue_message_resume_preserves_browser_task_metadata(monkeypatch):
    original_request = SimpleNamespace(
        request_id="req-123",
        status=message_queue_module.MessageRequestStatus.COMPLETED,
        user_message="old message",
        meta={
            "browser_task": {
                "session_id": "conv-1--browser-file-a",
                "status": "needs_input",
                "input_request": {"request_id": "input-123"},
            },
            "existing_flag": True,
            "agent_id": "supervisor",
        },
        updated_at=None,
    )
    conversation = SimpleNamespace(
        conversation_id="conv-1",
        meta={"agent_id": "supervisor"},
        updated_at=None,
    )
    fake_db = _FakeSession(conversation, original_request)

    async def _fake_send_to_conversation(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        message_queue_module,
        "SessionLocal",
        lambda: fake_db,
    )
    monkeypatch.setattr(
        message_queue_module.sse_manager,
        "send_to_conversation",
        _fake_send_to_conversation,
    )

    request_id = asyncio.run(
        message_queue_module.MessageQueueService().enqueue_message(
            conversation_id="conv-1",
            user_message="resume with article type Shirts",
            agent_id="supervisor",
            resume=True,
            resume_values={
                "request_id": "input-123",
                "session_id": "conv-1--browser-file-a",
                "values": {"article_type": "Shirts"},
            },
            resume_message="Component submitted.",
            workspace_id="ws-1",
            user_id="user-1",
            customer_id="cust-1",
            schema_name="public",
            kind="chat",
            autonomy=3,
            enc_token="legacy_session_cookie=test-cookie",
            llm_model="gpt-test",
            user_email="user@example.com",
        )
    )

    assert request_id == "req-123"
    assert (
        original_request.status
        == message_queue_module.MessageRequestStatus.PENDING
    )
    assert original_request.user_message == "resume with article type Shirts"
    assert original_request.meta["browser_task"] == {
        "session_id": "conv-1--browser-file-a",
        "status": "needs_input",
        "input_request": {"request_id": "input-123"},
    }
    assert original_request.meta["existing_flag"] is True
    assert original_request.meta["resume"] is True
    assert (
        original_request.meta["resume_values"]["values"]["article_type"]
        == "Shirts"
    )
    assert original_request.meta["resume_message"] is None
    assert fake_db.added, "expected resume user message to be persisted"
    assert fake_db.closed is True
