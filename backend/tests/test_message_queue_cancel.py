import asyncio
from types import SimpleNamespace

from services import message_queue as message_queue_module


class _FakeQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._result


class _FakeSession:
    def __init__(self, request):
        self._request = request
        self.commits = 0
        self.closed = False

    def query(self, model):
        if model is message_queue_module.MessageRequests:
            return _FakeQuery(self._request)
        raise AssertionError(f"unexpected model: {model}")

    def commit(self):
        self.commits += 1

    def close(self):
        self.closed = True


def test_cancel_request_marks_pending_request_cancelled(monkeypatch):
    request = SimpleNamespace(
        request_id="req-1",
        conversation_id="conv-1",
        workspace_id="ws-1",
        status=message_queue_module.MessageRequestStatus.PENDING,
        meta={"browser_task": {"session_id": "session-1"}},
        error_message=None,
        processed_at=None,
        updated_at=None,
    )
    fake_db = _FakeSession(request)

    monkeypatch.setattr(
        message_queue_module,
        "SessionLocal",
        lambda: fake_db,
    )

    result = asyncio.run(
        message_queue_module.MessageQueueService().cancel_request(
            workspace_id="ws-1",
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert (
        request.status
        == message_queue_module.MessageRequestStatus.CANCELLED
    )
    assert request.processed_at is not None
    assert request.meta["cancelled_by"] == "user"
    assert result == {
        "request_id": "req-1",
        "conversation_id": "conv-1",
        "status": "cancelled",
        "cancelled": True,
        "changed": True,
        "browser_session_id": "session-1",
    }
    assert fake_db.commits == 1
    assert fake_db.closed is True


def test_cancel_request_leaves_completed_request_unchanged(monkeypatch):
    request = SimpleNamespace(
        request_id="req-1",
        conversation_id="conv-1",
        workspace_id="ws-1",
        status=message_queue_module.MessageRequestStatus.COMPLETED,
        meta={},
        error_message=None,
        processed_at=None,
        updated_at=None,
    )
    fake_db = _FakeSession(request)

    monkeypatch.setattr(
        message_queue_module,
        "SessionLocal",
        lambda: fake_db,
    )

    result = asyncio.run(
        message_queue_module.MessageQueueService().cancel_request(
            workspace_id="ws-1",
            conversation_id="conv-1",
            request_id="req-1",
        )
    )

    assert (
        request.status
        == message_queue_module.MessageRequestStatus.COMPLETED
    )
    assert result == {
        "request_id": "req-1",
        "conversation_id": "conv-1",
        "status": "completed",
        "cancelled": False,
        "changed": False,
        "browser_session_id": None,
    }
    assert fake_db.commits == 0
    assert fake_db.closed is True
