import os
import sys
from types import SimpleNamespace

import pytest


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import conversation_plan  # noqa: E402
from tools import conversation_plan as conversation_plan_tool  # noqa: E402


def test_apply_conversation_plan_update_merges_by_id_and_preserves_order():
    current_plan = {
        "plan_id": "plan-1",
        "agent_id": "bug_report_agent",
        "scope": "bug_report",
        "status": "draft",
        "planning_mode": "auto",
        "items": [
            {
                "id": "resolve_repo",
                "content": "Resolve repository",
                "status": "completed",
            },
            {
                "id": "search_existing",
                "content": "Search existing work",
                "status": "pending",
            },
        ],
    }

    updated = conversation_plan.apply_conversation_plan_update(
        current_plan,
        items=[
            {
                "id": "search_existing",
                "content": "Search GitHub and ClickUp",
                "status": "in_progress",
            },
            {
                "id": "inspect_code",
                "content": "Inspect relevant code paths",
                "status": "pending",
            },
        ],
        merge=True,
        status="in_progress",
    )

    assert [item["id"] for item in updated["items"]] == [
        "resolve_repo",
        "search_existing",
        "inspect_code",
    ]
    assert updated["items"][1]["content"] == "Search GitHub and ClickUp"
    assert updated["counts"] == {
        "completed": 1,
        "in_progress": 1,
        "pending": 1,
    }
    assert updated["has_in_progress"] is True
    assert updated["in_progress_ids"] == ["search_existing"]


def test_apply_conversation_plan_update_allows_parallel_in_progress_items():
    current_plan = {
        "plan_id": "plan-1",
        "agent_id": "bug_report_agent",
        "scope": "bug_report",
        "status": "in_progress",
        "planning_mode": "auto",
        "items": [
            {
                "id": "resolve_repo",
                "content": "Resolve repository",
                "status": "completed",
            },
            {
                "id": "search_existing",
                "content": "Search existing work",
                "status": "in_progress",
            },
            {
                "id": "inspect_code",
                "content": "Inspect relevant code paths",
                "status": "pending",
            },
        ],
    }

    updated = conversation_plan.apply_conversation_plan_update(
        current_plan,
        items=[
            {
                "id": "inspect_code",
                "content": "Inspect relevant code paths",
                "status": "in_progress",
            },
            {
                "id": "draft_report",
                "content": "Draft the investigation summary",
                "status": "pending",
            },
        ],
        merge=True,
        status="in_progress",
    )

    assert [item["id"] for item in updated["items"]] == [
        "resolve_repo",
        "search_existing",
        "inspect_code",
        "draft_report",
    ]
    assert updated["counts"] == {
        "completed": 1,
        "in_progress": 2,
        "pending": 1,
    }
    assert updated["has_in_progress"] is True
    assert updated["in_progress_ids"] == ["search_existing", "inspect_code"]


def test_apply_conversation_plan_update_allows_partial_patch_for_existing_item(
):
    current_plan = {
        "plan_id": "plan-1",
        "agent_id": "bug_report_agent",
        "scope": "bug_report",
        "status": "in_progress",
        "planning_mode": "auto",
        "items": [
            {
                "id": "inspect_repo",
                "content": "Inspect repository",
                "status": "pending",
            },
            {
                "id": "report",
                "content": "Draft final report",
                "status": "pending",
            },
        ],
    }

    updated = conversation_plan.apply_conversation_plan_update(
        current_plan,
        items=[
            {
                "id": "inspect_repo",
                "status": "completed",
            }
        ],
        merge=True,
    )

    assert updated["items"] == [
        {
            "id": "inspect_repo",
            "content": "Inspect repository",
            "status": "completed",
        },
        {
            "id": "report",
            "content": "Draft final report",
            "status": "pending",
        },
    ]


def test_apply_conversation_plan_update_rejects_new_partial_item_patch():
    current_plan = {
        "plan_id": "plan-1",
        "agent_id": "bug_report_agent",
        "scope": "bug_report",
        "status": "in_progress",
        "planning_mode": "auto",
        "items": [
            {
                "id": "inspect_repo",
                "content": "Inspect repository",
                "status": "pending",
            },
            {
                "id": "report",
                "content": "Draft final report",
                "status": "pending",
            },
        ],
    }

    with pytest.raises(ValueError, match="non-empty 'content'"):
        conversation_plan.apply_conversation_plan_update(
            current_plan,
            items=[
                {
                    "id": "check_git_history",
                    "status": "completed",
                }
            ],
            merge=True,
        )


def test_apply_conversation_plan_update_rejects_single_step_plan_unless_skipped(
):
    with pytest.raises(ValueError, match="single-step plan"):
        conversation_plan.apply_conversation_plan_update(
            None,
            items=[
                {
                    "id": "only_step",
                    "content": "Do the task",
                    "status": "pending",
                }
            ],
            merge=False,
        )

    skipped = conversation_plan.apply_conversation_plan_update(
        None,
        items=[
            {
                "id": "only_step",
                "content": "Do the task",
                "status": "pending",
            }
        ],
        merge=False,
        planning_mode="skipped",
        status="skipped",
    )

    assert skipped["planning_mode"] == "skipped"
    assert skipped["items"][0]["id"] == "only_step"


def test_upsert_and_get_conversation_plan_use_conversation_meta(monkeypatch):
    class FakeQuery:
        def __init__(self, conversation):
            self.conversation = conversation

        def filter(self, *args, **kwargs):
            return self

        def first(self):
            return self.conversation

    class FakeDB:
        def __init__(self, conversation):
            self.conversation = conversation
            self.commits = 0
            self.rollbacks = 0

        def query(self, *args, **kwargs):
            return FakeQuery(self.conversation)

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

        def close(self):
            return None

    conversation = SimpleNamespace(
        conversation_id="conv-1",
        meta={},
        updated_at=None,
    )

    def fake_session_local():
        return FakeDB(conversation)

    monkeypatch.setattr(conversation_plan, "SessionLocal", fake_session_local)

    created = conversation_plan.upsert_conversation_plan(
        "conv-1",
        items=[
            {
                "id": "resolve_repo",
                "content": "Resolve target repository",
                "status": "pending",
            },
            {
                "id": "search_existing",
                "content": "Search existing GitHub and ClickUp work",
                "status": "pending",
            },
        ],
        merge=False,
        agent_id="bug_report_agent",
        scope="bug_report",
        source_summary="Investigate duplicate bug report",
        summary="Initial investigation plan",
    )

    assert (
        conversation.meta[
            conversation_plan.CONVERSATION_PLAN_META_KEY
        ]["scope"]
        == "bug_report"
    )
    assert created["counts"] == {"pending": 2}

    updated = conversation_plan.upsert_conversation_plan(
        "conv-1",
        items=[
            {
                "id": "resolve_repo",
                "content": "Resolve target repository",
                "status": "completed",
            },
            {
                "id": "inspect_code",
                "content": "Inspect relevant code paths",
                "status": "in_progress",
            },
        ],
        merge=True,
        status="in_progress",
        notes="Repository resolved, moving into code diagnosis.",
    )

    assert [item["id"] for item in updated["items"]] == [
        "resolve_repo",
        "search_existing",
        "inspect_code",
    ]
    assert updated["status"] == "in_progress"
    assert updated["counts"] == {
        "completed": 1,
        "pending": 1,
        "in_progress": 1,
    }

    fetched = conversation_plan.get_conversation_plan("conv-1")

    assert fetched is not None
    assert fetched["plan_id"] == updated["plan_id"]
    assert (
        fetched["notes"] == "Repository resolved, moving into code diagnosis."
    )
    assert fetched["scope"] == "bug_report"


def test_normalize_conversation_plan_preserves_multiple_in_progress_ids():
    normalized = conversation_plan.normalize_conversation_plan(
        {
            "plan_id": "plan-1",
            "planning_mode": "auto",
            "items": [
                {
                    "id": "search_existing",
                    "content": "Search existing work",
                    "status": "in_progress",
                },
                {
                    "id": "inspect_code",
                    "content": "Inspect relevant code paths",
                    "status": "in_progress",
                },
                {
                    "id": "write_summary",
                    "content": "Write summary",
                    "status": "completed",
                },
            ],
        }
    )

    assert normalized["counts"] == {
        "in_progress": 2,
        "completed": 1,
    }
    assert normalized["has_in_progress"] is True
    assert normalized["in_progress_ids"] == ["search_existing", "inspect_code"]


def test_emit_plan_update_includes_agent_specific_labels():
    captured: list[str] = []

    conversation_plan_tool._emit_plan_update(
        writer=captured.append,
        message="Updated plan.",
        plan={
            "plan_id": "plan-1",
            "agent_id": "bug_report_agent",
            "items": [],
        },
        action="update",
    )

    assert len(captured) == 1
    payload = conversation_plan_tool.json.loads(captured[0])

    assert payload["event"] == "plan_update"
    assert payload["agent_id"] == "bug_report_agent"
    assert payload["agent_label"] == "Bug Report Agent"
    assert payload["plan_label"] == "Bug Report Agent plan"
