from types import SimpleNamespace

import pytest

from agents.sub_agents import _build_nested_agent_config
from cruds.db import LLMTokenUsageEvent, UserTokenCredit
from services import token_credits


class _Query:
    def __init__(self, session, model):
        self.session = session
        self.model = model
        self._user_id = None
        self._request_id = None

    def filter(self, *conditions):
        for condition in conditions:
            left = str(getattr(condition, "left", ""))
            right = getattr(getattr(condition, "right", None), "value", None)
            if left.endswith(".user_id"):
                self._user_id = right
            elif left.endswith(".request_id"):
                self._request_id = right
        return self

    def with_for_update(self):
        return self

    def first(self):
        if self.model is UserTokenCredit:
            return self.session.store["credits"].get(self._user_id)
        return None

    def all(self):
        if self.model is LLMTokenUsageEvent and self._request_id is not None:
            return [
                event
                for event in self.session.store["events"]
                if event.request_id == self._request_id
            ]
        return []


class _Session:
    def __init__(self, store):
        self.store = store

    def query(self, model):
        return _Query(self, model)

    def add(self, value):
        if isinstance(value, UserTokenCredit):
            self.store["credits"][value.user_id] = value
        elif isinstance(value, LLMTokenUsageEvent):
            self.store["events"].append(value)

    def flush(self):
        return None

    def commit(self):
        return None

    def rollback(self):
        return None

    def close(self):
        return None


@pytest.fixture
def in_memory_token_store(monkeypatch):
    store = {"credits": {}, "events": []}
    monkeypatch.setattr(token_credits, "LLM_CREDIT_TOKEN_LIMIT", 10)
    monkeypatch.setattr(token_credits, "SessionLocal", lambda: _Session(store))
    return store


def test_credit_rows_use_default_limit_and_track_usage(in_memory_token_store):
    credit = token_credits.get_or_create_user_credit("user-1")

    assert credit.token_limit == 10
    assert credit.total_tokens_used == 0

    usage = token_credits.record_llm_usage(
        user_id="user-1",
        workspace_id="ws-1",
        conversation_id="conv-1",
        request_id="req-1",
        agent_id="supervisor",
        model="gpt-4.1",
        usage=token_credits.TokenUsage(input_tokens=3, output_tokens=4),
    )

    assert usage.total_tokens == 7
    assert in_memory_token_store["credits"]["user-1"].input_tokens_used == 3
    assert in_memory_token_store["credits"]["user-1"].output_tokens_used == 4
    assert in_memory_token_store["credits"]["user-1"].total_tokens_used == 7
    assert len(in_memory_token_store["events"]) == 1

    summary = token_credits.get_user_credit_summary("user-1")
    assert summary["remaining_tokens"] == 3


def test_preflight_fails_when_credit_is_exhausted(in_memory_token_store):
    in_memory_token_store["credits"]["user-1"] = UserTokenCredit(
        user_id="user-1",
        token_limit=10,
        total_tokens_used=10,
        input_tokens_used=5,
        output_tokens_used=5,
    )

    with pytest.raises(token_credits.TokenCreditExceededError):
        token_credits.assert_user_has_credit("user-1")


def test_extracts_usage_from_langchain_llm_output():
    response = SimpleNamespace(
        llm_output={
            "token_usage": {
                "prompt_tokens": 11,
                "completion_tokens": 13,
                "total_tokens": 24,
            }
        }
    )

    usage = token_credits.extract_token_usage(response)

    assert usage.input_tokens == 11
    assert usage.output_tokens == 13
    assert usage.total_tokens == 24


def test_extracts_usage_from_message_usage_metadata():
    message = SimpleNamespace(
        usage_metadata={
            "input_tokens": 5,
            "output_tokens": 8,
            "total_tokens": 13,
        }
    )
    generation = SimpleNamespace(message=message)
    response = SimpleNamespace(generations=[[generation]])

    usage = token_credits.extract_token_usage(response)

    assert usage.input_tokens == 5
    assert usage.output_tokens == 8
    assert usage.total_tokens == 13


def test_nested_agent_config_preserves_quota_callbacks_and_metadata():
    callback = token_credits.token_credit_callback(
        user_id="user-1",
        workspace_id="ws-1",
        conversation_id="conv-1",
        request_id="req-1",
        agent_id="supervisor",
    )
    nested = _build_nested_agent_config(
        {
            "callbacks": [callback],
            "metadata": {"user_id": "user-1", "request_id": "req-1"},
            "configurable": {"thread_id": "conv-1"},
        },
        checkpoint_ns="browser_agent",
    )

    assert nested["callbacks"] == [callback]
    assert nested["metadata"]["user_id"] == "user-1"
    assert nested["configurable"]["checkpoint_ns"] == "browser_agent"
