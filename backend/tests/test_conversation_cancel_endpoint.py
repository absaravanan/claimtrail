from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from endpoints import conversations
from services import checkpoint_history


def _make_test_client() -> TestClient:
    app = FastAPI()
    app.include_router(conversations.router)
    app.dependency_overrides[conversations.get_business_api_user] = (
        lambda: SimpleNamespace(user_id="user-1", email="user@example.com")
    )
    return TestClient(app)


def test_cancel_endpoint_stops_browser_session_and_emits_cancel_event(
    monkeypatch,
):
    calls: list[tuple] = []

    async def fake_cancel_request(**kwargs):
        calls.append(("cancel_request", kwargs))
        return {
            "request_id": "req-1",
            "conversation_id": "conv-1",
            "status": "cancelled",
            "cancelled": True,
            "changed": True,
            "browser_session_id": "session-1",
        }

    async def fake_emit_processing_cancelled(
        *,
        conversation_id: str,
        request_id: str,
    ):
        calls.append(
            ("emit_processing_cancelled", conversation_id, request_id)
        )

    async def fake_sanitize_conversation_checkpoint_history(**kwargs):
        calls.append(("sanitize_conversation_checkpoint_history", kwargs))
        return ["", "browser_agent"]

    class _FakeBrowserSessionClient:
        async def graceful_stop(self, session_id: str):
            calls.append(("graceful_stop", session_id))

    monkeypatch.setattr(
        conversations.message_queue_service,
        "cancel_request",
        fake_cancel_request,
    )
    monkeypatch.setattr(
        conversations,
        "_emit_processing_cancelled",
        fake_emit_processing_cancelled,
    )
    monkeypatch.setattr(
        conversations,
        "BrowserSessionClient",
        _FakeBrowserSessionClient,
    )
    monkeypatch.setattr(
        conversations,
        "set_active_session_state",
        lambda conversation_id, **kwargs: calls.append(
            ("set_active_session_state", conversation_id, kwargs)
        ),
    )
    monkeypatch.setattr(
        checkpoint_history,
        "sanitize_conversation_checkpoint_history",
        fake_sanitize_conversation_checkpoint_history,
    )

    client = _make_test_client()
    response = client.post(
        "/conversations/conv-1/requests/req-1/cancel",
        params={"workspace_id": "ws-1"},
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "request_id": "req-1",
        "conversation_id": "conv-1",
        "status": "cancelled",
        "cancelled": True,
    }
    assert (
        "cancel_request",
        {
            "workspace_id": "ws-1",
            "conversation_id": "conv-1",
            "request_id": "req-1",
        },
    ) in calls
    assert (
        "set_active_session_state",
        "conv-1",
        {"session_id": "session-1", "status": "stopping"},
    ) in calls
    assert ("graceful_stop", "session-1") in calls
    assert (
        "sanitize_conversation_checkpoint_history",
        {
            "conversation_id": "conv-1",
            "workspace_id": "ws-1",
            "user_id": "user-1",
            "checkpoint_namespaces": ("",),
        },
    ) in calls
    assert (
        "emit_processing_cancelled",
        "conv-1",
        "req-1",
    ) in calls
