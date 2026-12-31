from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient

from cruds.db import QuickPrompt, QuickPromptScopeType, get_db
from endpoints import quick_prompts
from services import rbac_service
from utils.dependencies import (
    APIAuthenticatedUser,
    get_business_api_user,
)


def _auth_user(
    *,
    user_id: str = "user-1",
    email: str = "dev@company.test",
) -> APIAuthenticatedUser:
    return APIAuthenticatedUser(
        user_id=user_id,
        email=email,
        name="Quick Prompt Tester",
        auth_source="test",
    )


def _prompt(
    *,
    quick_prompt_id: str,
    title: str,
    scope_type: QuickPromptScopeType,
    user_id: str | None = None,
    text: str | None = None,
    sort_order: int = 0,
    is_active: bool = True,
    created_at: datetime | None = None,
) -> QuickPrompt:
    prompt = QuickPrompt(
        quick_prompt_id=quick_prompt_id,
        title=title,
        text=text or title,
        icon=None,
        scope_type=scope_type,
        user_id=user_id,
        sort_order=sort_order,
        is_active=is_active,
        meta={},
    )
    if created_at is not None:
        prompt.created_at = created_at
    return prompt


class _FakeQuery:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class _FakeDb:
    def __init__(self, rows):
        self.rows = rows

    def query(self, model):
        if model is not QuickPrompt:
            raise AssertionError(f"Unexpected model queried: {model}")
        return _FakeQuery(self.rows)

    def add(self, value):
        self.rows.append(value)

    def commit(self):
        return None

    def refresh(self, _value):
        return None


def _build_client(
    fake_db: _FakeDb,
    *,
    auth_user: APIAuthenticatedUser | None = None,
) -> TestClient:
    app = FastAPI()
    app.include_router(quick_prompts.router)
    app.dependency_overrides[get_db] = lambda: fake_db
    app.dependency_overrides[get_business_api_user] = (
        lambda: auth_user or _auth_user()
    )
    return TestClient(app)


def test_list_quick_prompts_returns_newest_created_first():
    fake_db = _FakeDb(
        [
            _prompt(
                quick_prompt_id="global-2",
                title="Global second",
                scope_type=QuickPromptScopeType.GLOBAL,
                sort_order=2,
                created_at=datetime(2026, 4, 16, 10, 0, 0),
            ),
            _prompt(
                quick_prompt_id="user-self",
                title="My prompt",
                scope_type=QuickPromptScopeType.USER,
                user_id="user-1",
                sort_order=2,
                created_at=datetime(2026, 4, 16, 12, 0, 0),
            ),
            _prompt(
                quick_prompt_id="user-other",
                title="Other prompt",
                scope_type=QuickPromptScopeType.USER,
                user_id="user-2",
                sort_order=9,
                created_at=datetime(2026, 4, 16, 13, 0, 0),
            ),
            _prompt(
                quick_prompt_id="global-1",
                title="Global first",
                scope_type=QuickPromptScopeType.GLOBAL,
                sort_order=2,
                created_at=datetime(2026, 4, 16, 11, 0, 0),
            ),
            _prompt(
                quick_prompt_id="global-0",
                title="Global highest",
                scope_type=QuickPromptScopeType.GLOBAL,
                sort_order=5,
                created_at=datetime(2026, 4, 16, 9, 0, 0),
            ),
        ]
    )

    client = _build_client(fake_db)
    response = client.get("/quick-prompts")

    assert response.status_code == 200
    payload = response.json()
    assert [item["quick_prompt_id"] for item in payload["data"]] == [
        "user-self",
        "global-1",
        "global-2",
        "global-0",
    ]
    assert payload["meta"]["total_count"] == 4


def test_list_quick_prompts_includes_hidden_prompts_for_management_views():
    visible = _prompt(
        quick_prompt_id="visible-prompt",
        title="Visible",
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    hidden = _prompt(
        quick_prompt_id="hidden-prompt",
        title="Hidden",
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    hidden.meta = {"show_in_empty_chat": False}

    fake_db = _FakeDb([visible, hidden])
    client = _build_client(fake_db)
    response = client.get("/quick-prompts")

    assert response.status_code == 200
    payload = response.json()
    assert [item["quick_prompt_id"] for item in payload["data"]] == [
        "hidden-prompt",
        "visible-prompt",
    ]
    assert payload["data"][0]["show_in_empty_chat"] is False
    assert payload["data"][1]["show_in_empty_chat"] is True


def test_list_quick_prompts_excludes_hidden_prompts_for_empty_chat_feed():
    visible = _prompt(
        quick_prompt_id="visible-prompt",
        title="Visible",
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    hidden = _prompt(
        quick_prompt_id="hidden-prompt",
        title="Hidden",
        scope_type=QuickPromptScopeType.GLOBAL,
    )
    hidden.meta = {"show_in_empty_chat": False}

    fake_db = _FakeDb([visible, hidden])
    client = _build_client(fake_db)
    response = client.get("/quick-prompts", params={"empty_chat_only": True})

    assert response.status_code == 200
    payload = response.json()
    assert [item["quick_prompt_id"] for item in payload["data"]] == [
        "visible-prompt"
    ]
    assert payload["data"][0]["show_in_empty_chat"] is True


def test_update_quick_prompt_rejects_prompt_owned_by_other_user():
    fake_db = _FakeDb(
        [
            _prompt(
                quick_prompt_id="other-user-prompt",
                title="Other prompt",
                scope_type=QuickPromptScopeType.USER,
                user_id="user-2",
            )
        ]
    )

    client = _build_client(fake_db)
    response = client.put(
        "/quick-prompts/other-user-prompt",
        json={"title": "Updated title"},
    )

    assert response.status_code == 404
    assert fake_db.rows[0].title == "Other prompt"


def test_admin_quick_prompt_routes_create_and_soft_delete_global_prompt(
    monkeypatch,
):
    monkeypatch.setattr(
        rbac_service,
        "user_has_permission",
        lambda *_args, **_kwargs: True,
    )
    fake_db = _FakeDb([])
    client = _build_client(
        fake_db,
        auth_user=_auth_user(email="owner@company.test"),
    )

    create_response = client.post(
        "/admin/quick-prompts",
        json={
            "title": "Global sample",
            "text": "Global sample body",
            "sort_order": 4,
            "show_in_empty_chat": False,
        },
    )

    assert create_response.status_code == 200
    created = create_response.json()["data"]
    assert created["scope_type"] == "global"
    assert created["user_id"] is None
    assert created["show_in_empty_chat"] is False

    list_response = client.get(
        "/admin/quick-prompts",
        params={"is_active": True},
    )
    assert list_response.status_code == 200
    assert [item["quick_prompt_id"] for item in list_response.json()["data"]] == [
        created["quick_prompt_id"]
    ]

    delete_response = client.delete(
        f"/admin/quick-prompts/{created['quick_prompt_id']}"
    )
    assert delete_response.status_code == 200
    assert fake_db.rows[0].is_active is False
