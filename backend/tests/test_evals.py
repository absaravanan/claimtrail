from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cruds.db import (
    EvalDefinition,
    EvalPrompt,
    EvalPromptRun,
    EvalPromptRunStatus,
    EvalRun,
    EvalRunStatus,
    get_db,
)
from endpoints import evals
from services import evals as eval_service
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
)


def _auth_user(
    *,
    user_id: str = "user-1",
    email: str = "dev@company.test",
    is_admin: bool = True,
) -> APIAuthenticatedUser:
    return APIAuthenticatedUser(
        user_id=user_id,
        email=email,
        name="Eval Tester",
        is_admin=is_admin,
        auth_source="test",
    )


class _FakeDb:
    def __init__(self):
        self.added = []

    def add(self, value):
        self.added.append(value)

    def flush(self):
        return None

    def commit(self):
        return None

    def refresh(self, _value):
        return None


def test_create_eval_run_builds_prompt_runs(monkeypatch):
    monkeypatch.setattr(
        eval_service,
        "validate_automation_agent",
        lambda agent_id: (agent_id, "conversation"),
    )
    evaluation = EvalDefinition(
        eval_id="eval-1",
        name="Regression suite",
        description="",
        agent_id="browser_agent",
        workspace_id="ws-1",
        created_by="user-1",
        meta={},
    )
    prompts = [
        EvalPrompt(
            prompt_id="prompt-1",
            eval_id="eval-1",
            position=0,
            name="Prompt A",
            prompt_text="Run the first prompt",
            meta={},
        ),
        EvalPrompt(
            prompt_id="prompt-2",
            eval_id="eval-1",
            position=1,
            name="Prompt B",
            prompt_text="Run the second prompt",
            meta={},
        ),
    ]
    fake_db = _FakeDb()

    run = eval_service.create_eval_run(
        fake_db,
        evaluation=evaluation,
        workspace_id="ws-active",
        prompts=prompts,
        worker_count=3,
        started_by="user-1",
        started_by_email="dev@company.test",
    )

    prompt_runs = [
        item for item in fake_db.added if isinstance(item, EvalPromptRun)
    ]
    assert run.worker_count == 3
    assert run.total_prompts == 2
    assert run.pending_prompt_count == 2
    assert run.workspace_id == "ws-active"
    assert run.meta["request_model_key"] == "conversation"
    assert run.meta["started_by_email"] == "dev@company.test"
    assert len(prompt_runs) == 2
    assert prompt_runs[0].run_id == run.run_id
    assert prompt_runs[0].position == 0
    assert prompt_runs[0].prompt_text == "Run the first prompt"


def test_refresh_eval_run_state_marks_run_failed(monkeypatch):
    run = EvalRun(
        run_id="run-1",
        eval_id="eval-1",
        agent_id="browser_agent",
        status=EvalRunStatus.PENDING,
        started_at=datetime(2026, 4, 16, 10, 0, 0),
    )
    prompt_runs = [
        EvalPromptRun(
            prompt_run_id="prompt-run-1",
            run_id="run-1",
            prompt_id="prompt-1",
            position=0,
            prompt_text="Prompt 1",
            status=EvalPromptRunStatus.COMPLETED,
        ),
        EvalPromptRun(
            prompt_run_id="prompt-run-2",
            run_id="run-1",
            prompt_id="prompt-2",
            position=1,
            prompt_text="Prompt 2",
            status=EvalPromptRunStatus.FAILED,
            error_message="Agent timed out",
        ),
    ]
    monkeypatch.setattr(
        eval_service,
        "list_eval_prompt_runs",
        lambda _db, _run_id: prompt_runs,
    )

    eval_service.refresh_eval_run_state(
        object(),
        run=run,
    )

    assert run.status == EvalRunStatus.FAILED
    assert run.completed_prompt_count == 1
    assert run.failed_prompt_count == 1
    assert run.pending_prompt_count == 0
    assert run.completed_at is not None
    assert run.error_message == "One or more prompts failed."


def test_run_eval_endpoint_queues_background_run(monkeypatch):
    app = FastAPI()
    app.include_router(evals.router)
    app.dependency_overrides[get_business_api_user] = lambda: _auth_user()
    app.dependency_overrides[get_db] = lambda: _FakeDb()

    monkeypatch.setattr(
        evals,
        "get_eval_by_id",
        lambda _db, _eval_id: EvalDefinition(
            eval_id="eval-1",
            name="Regression suite",
            description="",
            agent_id="browser_agent",
            workspace_id="ws-1",
            created_by="user-1",
            is_active=True,
            meta={},
        ),
    )
    monkeypatch.setattr(
        evals,
        "list_eval_prompts",
        lambda _db, _eval_id: [
            EvalPrompt(
                prompt_id="prompt-1",
                eval_id="eval-1",
                position=0,
                name="Prompt A",
                prompt_text="Check the flow",
                meta={},
            )
        ],
    )
    queued_run = EvalRun(
        run_id="run-1",
        eval_id="eval-1",
        workspace_id="ws-1",
        started_by="user-1",
        agent_id="browser_agent",
        status=EvalRunStatus.PENDING,
        worker_count=2,
        total_prompts=1,
        pending_prompt_count=1,
        completed_prompt_count=0,
        failed_prompt_count=0,
        meta={},
    )
    captured_workspace_ids: list[str] = []

    def _fake_create_eval_run(*_args, **kwargs):
        captured_workspace_ids.append(kwargs["workspace_id"])
        return queued_run

    monkeypatch.setattr(
        evals,
        "create_eval_run",
        _fake_create_eval_run,
    )

    kicked_off: list[str] = []

    async def _fake_kickoff(run_id: str):
        kicked_off.append(run_id)

    monkeypatch.setattr(evals.eval_service, "kickoff_run", _fake_kickoff)

    client = TestClient(app)
    response = client.post(
        "/admin/evals/eval-1/runs",
        json={"worker_count": 2},
    )

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["run_id"] == "run-1"
    assert payload["status"] == "pending"
    assert kicked_off == ["run-1"]
    assert captured_workspace_ids == ["user-1"]
