import asyncio
from datetime import datetime

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from endpoints import conversations
from services import message_queue as message_queue_module
from utils.dependencies import APIAuthenticatedUser, get_business_api_user


def _make_test_client() -> TestClient:
    app = FastAPI()
    app.include_router(
        conversations.router,
        dependencies=[Depends(get_business_api_user)],
    )
    app.dependency_overrides[get_business_api_user] = lambda: APIAuthenticatedUser(
        user_id="user-1",
        email="user@test.local",
        name="Test User",
        is_admin=True,
        auth_source="test",
    )
    return TestClient(app)


class _FakeExecuteResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows, captured):
        self._rows = rows
        self._captured = captured

    def execute(self, _sql, params):
        self._captured["params"] = params
        return _FakeExecuteResult(self._rows)

    def close(self):
        return None


def test_search_conversations_service_shapes_title_and_message_matches(
    monkeypatch,
):
    now = datetime(2026, 4, 2, 12, 0, 0)
    captured = {}
    fake_rows = [
        {
            "conversation_id": "conv-title",
            "workspace_id": "ws-1",
            "message_id": None,
            "conversation_title": "Quarterly Budget Review",
            "role": None,
            "created_at": None,
            "updated_at": None,
            "content": "",
            "matched_on": "title",
            "rank": 0.9,
            "snippet": "Quarterly Budget Review",
        },
        {
            "conversation_id": "conv-message",
            "workspace_id": "ws-1",
            "message_id": "msg-1",
            "conversation_title": "Sales follow-up",
            "role": "assistant",
            "created_at": now,
            "updated_at": now,
            "content": (
                "Budget variance dropped by 12 percent compared to forecast."
            ),
            "matched_on": "message",
            "rank": 0.7,
            "snippet": "",
        },
    ]

    monkeypatch.setattr(
        message_queue_module,
        "SessionLocal",
        lambda: _FakeSession(fake_rows, captured),
    )

    results = asyncio.run(
        message_queue_module.message_queue_service.search_conversations(
            workspace_id="ws-1",
            query="  budget review  ",
            limit=99,
        )
    )

    assert captured["params"] == {
        "workspace_id": "ws-1",
        "query": "budget review",
        "limit": 50,
    }
    assert results[0]["matched_on"] == "title"
    assert results[0]["conversation_title"] == "Quarterly Budget Review"
    assert results[0]["workspace_id"] == "ws-1"
    assert results[0]["snippet"] == "Title: Quarterly Budget Review"
    assert results[1]["matched_on"] == "message"
    assert results[1]["conversation_title"] == "Sales follow-up"
    assert results[1]["snippet"].startswith("Budget variance dropped")
    assert results[1]["created_at"] == now.isoformat()


def test_search_conversations_endpoint_returns_success_payload(monkeypatch):
    client = _make_test_client()
    captured = {}

    async def _fake_search_conversations(
        *,
        workspace_id: str,
        query: str,
        limit: int,
    ):
        captured["workspace_id"] = workspace_id
        captured["query"] = query
        captured["limit"] = limit
        return [
            {
                "conversation_id": "conv-1",
                "workspace_id": "ws-1",
                "message_id": "msg-1",
                "conversation_title": "Revenue plan",
                "snippet": "Forecast revenue increased.",
                "role": "assistant",
                "created_at": "2026-04-02T12:00:00",
                "updated_at": "2026-04-02T12:00:00",
                "matched_on": "message",
                "rank": 0.88,
            }
        ]

    monkeypatch.setattr(
        conversations.message_queue_service,
        "search_conversations",
        _fake_search_conversations,
    )

    response = client.get(
        "/conversations-search",
        params={"q": "forecast", "limit": 15, "workspace_id": "ws-1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    assert body["data"]["query"] == "forecast"
    assert body["data"]["total_count"] == 1
    assert body["data"]["results"][0]["conversation_id"] == "conv-1"
    assert body["data"]["results"][0]["workspace_id"] == "ws-1"
    assert captured == {
        "workspace_id": "ws-1",
        "query": "forecast",
        "limit": 15,
    }


def test_search_admin_conversations_endpoint_returns_success_payload(monkeypatch):
    client = _make_test_client()
    captured = {}

    async def _fake_search_conversations(
        *,
        workspace_id: str | None,
        query: str,
        limit: int,
    ):
        captured["workspace_id"] = workspace_id
        captured["query"] = query
        captured["limit"] = limit
        return [
            {
                "conversation_id": "conv-2",
                "workspace_id": "ws-1",
                "message_id": "msg-9",
                "conversation_title": "Quarterly ops review",
                "snippet": "Warehouse SLA slipped last week.",
                "role": "assistant",
                "created_at": "2026-04-05T09:30:00",
                "updated_at": "2026-04-05T09:30:00",
                "matched_on": "message",
                "rank": 0.91,
            }
        ]

    monkeypatch.setattr(
        conversations.message_queue_service,
        "search_conversations",
        _fake_search_conversations,
    )

    response = client.get(
        "/admin/conversations-search",
        params={"q": "warehouse", "limit": 10, "workspace_id": "ws-1"},
        headers={"X-Workspace-Id": "ws-1"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "SUCCESS"
    assert body["data"]["query"] == "warehouse"
    assert body["data"]["results"][0]["conversation_id"] == "conv-2"
    assert body["data"]["results"][0]["workspace_id"] == "ws-1"
    assert captured == {
        "workspace_id": "ws-1",
        "query": "warehouse",
        "limit": 10,
    }
