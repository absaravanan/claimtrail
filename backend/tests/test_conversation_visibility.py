import asyncio
from datetime import datetime
from types import SimpleNamespace

from endpoints import conversations
from services import message_queue as message_queue_module


class _SingleResultQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *_args, **_kwargs):
        return self

    def first(self):
        return self._result


class _SequenceCountQuery:
    def __init__(self, values):
        self._values = list(values)

    def filter(self, *_args, **_kwargs):
        return self

    def scalar(self):
        return self._values.pop(0)

    def count(self):
        return self._values.pop(0)


class _ListQuery:
    def __init__(self, rows):
        self._rows = rows

    def filter(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def offset(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def with_entities(self, *_args, **_kwargs):
        return self

    def group_by(self, *_args, **_kwargs):
        return self

    def all(self):
        return self._rows

    def scalar(self):
        return len(self._rows)


class _EnqueueSession:
    def __init__(self):
        self.added = []
        self.closed = False
        self.commits = 0

    def query(self, model, *_args):
        if model is message_queue_module.Conversations:
            return _SingleResultQuery(None)
        raise AssertionError(f"unexpected query model: {model}")

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.commits += 1

    def rollback(self):
        return None

    def close(self):
        self.closed = True


class _ConversationListSession:
    def __init__(self, conversations_rows, count_values):
        self._conversations_rows = conversations_rows
        self._count_query = _SequenceCountQuery(count_values)
        self.closed = False

    def query(self, model, *_args):
        if model is message_queue_module.Conversations:
            return _ListQuery(self._conversations_rows)
        return self._count_query

    def close(self):
        self.closed = True


class _SearchExecuteResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def all(self):
        return self._rows


class _SearchSession:
    def __init__(self, captured):
        self._captured = captured

    def execute(self, sql, params):
        self._captured["sql"] = str(sql)
        self._captured["params"] = params
        return _SearchExecuteResult([])

    def close(self):
        return None


class _StatusSession:
    def __init__(self, conversations_rows, pending_counts):
        self._conversations_rows = conversations_rows
        self._pending_query = _SequenceCountQuery(pending_counts)

    def query(self, model, *_args):
        if model is conversations.Conversations:
            return _ListQuery(self._conversations_rows)
        if model is conversations.MessageRequests:
            return self._pending_query
        if model is conversations.ConversationMessages:
            return _ListQuery([])
        raise AssertionError(f"unexpected query model: {model}")


class _AdminSubquery:
    def __init__(self):
        self.c = SimpleNamespace(
            conversation_id=conversations.MessageRequests.conversation_id,
            first_created=conversations.MessageRequests.created_at,
            user_id=conversations.MessageRequests.meta["user_id"].astext,
        )


class _AdminQuery:
    def __init__(self, *, rows=None, scalar_value=None, subquery_value=None):
        self._rows = rows or []
        self._scalar_value = scalar_value
        self._subquery_value = subquery_value

    def filter(self, *_args, **_kwargs):
        return self

    def group_by(self, *_args, **_kwargs):
        return self

    def subquery(self):
        return self._subquery_value

    def join(self, *_args, **_kwargs):
        return self

    def with_entities(self, *_args, **_kwargs):
        return self

    def order_by(self, *_args, **_kwargs):
        return self

    def offset(self, *_args, **_kwargs):
        return self

    def limit(self, *_args, **_kwargs):
        return self

    def all(self):
        return self._rows

    def scalar(self):
        return self._scalar_value


class _AdminSession:
    def __init__(self, conversations_rows):
        first_request_subq = _AdminSubquery()
        first_request_user = _AdminSubquery()
        self._queries = [
            _AdminQuery(subquery_value=first_request_subq),
            _AdminQuery(subquery_value=first_request_user),
            _AdminQuery(
                rows=conversations_rows,
                scalar_value=len(conversations_rows),
            ),
            _AdminQuery(
                rows=[
                    SimpleNamespace(
                        conversation_id=conversations_rows[0].conversation_id,
                        user_id=None,
                    )
                ]
            ),
            _AdminQuery(
                rows=[
                    SimpleNamespace(
                        conversation_id=conversations_rows[0].conversation_id,
                        cnt=2,
                    )
                ]
            ),
        ]

    def query(self, *_args, **_kwargs):
        return self._queries.pop(0)


def test_enqueue_message_sets_hide_from_conversation_list_on_new_conversation(
    monkeypatch,
):
    fake_db = _EnqueueSession()

    async def _fake_send_to_conversation(*_args, **_kwargs):
        return None

    monkeypatch.setattr(message_queue_module, "SessionLocal", lambda: fake_db)
    monkeypatch.setattr(
        message_queue_module.os,
        "makedirs",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(
        message_queue_module.sse_manager,
        "send_to_conversation",
        _fake_send_to_conversation,
    )
    monkeypatch.setattr(
        message_queue_module.rbac_service,
        "agent_requires_internal_access",
        lambda _agent_id: False,
    )
    monkeypatch.setattr(
        message_queue_module.rbac_service,
        "agent_requires_restricted_permission",
        lambda _agent_id: False,
    )

    request_id = asyncio.run(
        message_queue_module.MessageQueueService().enqueue_message(
            conversation_id="conv-hidden",
            user_message="process the helper task",
            agent_id="background_helper_agent",
            workspace_id="ws-1",
            user_id="user-1",
            user_email="user@example.com",
            hide_from_conversation_list=True,
        )
    )

    conversation = next(
        obj
        for obj in fake_db.added
        if isinstance(obj, message_queue_module.Conversations)
    )
    assert request_id
    assert conversation.meta["hide_from_conversation_list"] is True
    assert fake_db.closed is True


def test_get_all_conversations_filters_hidden_from_list_meta(monkeypatch):
    now = datetime(2026, 4, 15, 10, 0, 0)
    fake_db = _ConversationListSession(
        conversations_rows=[
            SimpleNamespace(
                conversation_id="conv-hidden",
                title="Hidden",
                is_hidden=False,
                created_at=now,
                updated_at=now,
                meta={"hide_from_conversation_list": True},
            ),
            SimpleNamespace(
                conversation_id="conv-visible",
                title="Visible",
                is_hidden=False,
                created_at=now,
                updated_at=now,
                meta={},
            ),
        ],
        count_values=[3],
    )

    monkeypatch.setattr(message_queue_module, "SessionLocal", lambda: fake_db)

    results = asyncio.run(
        message_queue_module.message_queue_service.get_all_conversations(
            workspace_id="ws-1"
        )
    )

    assert [item["id"] for item in results] == ["conv-visible"]


def test_search_conversations_sql_excludes_hidden_from_list(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        message_queue_module,
        "SessionLocal",
        lambda: _SearchSession(captured),
    )

    results = asyncio.run(
        message_queue_module.message_queue_service.search_conversations(
            workspace_id="ws-1",
            query="budget",
            limit=10,
        )
    )

    assert results == []
    assert "hide_from_conversation_list" in captured["sql"]


def test_get_all_conversations_status_filters_hidden_from_list_meta():
    now = datetime(2026, 4, 15, 10, 0, 0)
    fake_db = _StatusSession(
        conversations_rows=[
            SimpleNamespace(
                conversation_id="conv-hidden",
                title="Hidden",
                is_hidden=False,
                created_at=now,
                updated_at=now,
                has_unread_response=False,
                meta={"hide_from_conversation_list": True},
            ),
            SimpleNamespace(
                conversation_id="conv-visible",
                title="Visible",
                is_hidden=False,
                created_at=now,
                updated_at=now,
                has_unread_response=True,
                meta={},
            ),
        ],
        pending_counts=[1],
    )

    result = asyncio.run(
        conversations.get_all_conversations_status(
            workspace_id="ws-1",
            db=fake_db,
        )
    )

    assert result.data["total_conversations"] == 1
    assert result.data["conversations"][0]["conversation_id"] == "conv-visible"


def test_admin_conversations_keeps_hidden_from_list_conversations(monkeypatch):
    now = datetime(2026, 4, 15, 10, 0, 0)
    fake_db = _AdminSession(
        conversations_rows=[
            SimpleNamespace(
                conversation_id="conv-hidden",
                workspace_id="ws-1",
                title="Hidden API Conversation",
                is_hidden=False,
                created_at=now,
                updated_at=now,
                meta={"hide_from_conversation_list": True},
            )
        ]
    )

    result = asyncio.run(
        conversations.list_admin_conversations(
            request=SimpleNamespace(),
            workspace_id=None,
            user_name=None,
            start_date=None,
            end_date=None,
            sort_by="updated_at",
            sort_order="desc",
            page=1,
            page_size=20,
            current_user=SimpleNamespace(email="owner@company.test"),
            db=fake_db,
        )
    )

    assert result.data.total_count == 1
    assert result.data.conversations[0].conversation_id == "conv-hidden"
