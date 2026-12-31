from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from endpoints import auth


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(auth.router, prefix="/api/v1")
    app.dependency_overrides[auth.get_db] = lambda: object()
    app.dependency_overrides[auth.get_current_user] = lambda: SimpleNamespace(
        user_id="user-1",
        email="local-user@localhost.local",
        name="Local User",
        avatar_url="https://example.com/avatar.png",
        is_admin=True,
        email_verified=True,
        is_active=True,
        last_login_at=None,
        created_at=None,
    )
    return TestClient(app)


def test_unified_context_returns_widget_compatible_payload():
    client = _make_client()

    response = client.get("/api/v1/auth/me/unified-context")

    assert response.status_code == 200
    assert response.json() == {
        "data": {
            "_id": "user-1",
            "email": "local-user@localhost.local",
            "name": "Local User",
            "imageUrl": "https://example.com/avatar.png",
            "lastActiveWorkspaceId": "user-1",
            "workspaces": [
                {
                    "_id": "user-1",
                    "name": "Local User",
                    "status": "active",
                    "role": "admin",
                }
            ],
        }
    }


def test_google_callback_redirects_to_hash_route(monkeypatch):
    client = _make_client()
    user = SimpleNamespace(
        user_id="user-1",
        email="local-user@localhost.local",
        name="Local User",
    )

    monkeypatch.setattr(auth.settings, "FRONTEND_URL", "http://localhost:3100")
    monkeypatch.setattr(
        auth.google_oauth_service,
        "handle_google_callback",
        AsyncMock(
            return_value={
                "google_id": "google-1",
                "email": "local-user@localhost.local",
                "name": "Local User",
                "picture": "https://example.com/avatar.png",
                "email_verified": True,
            }
        ),
    )
    monkeypatch.setattr(auth.auth_service, "get_user_by_provider", AsyncMock(return_value=user))
    monkeypatch.setattr(auth.auth_service, "update_last_login", AsyncMock(return_value=None))
    monkeypatch.setattr(auth.auth_service, "create_session", AsyncMock(return_value=None))
    monkeypatch.setattr(
        auth,
        "create_token_pair",
        lambda user_id, email: {
            "access_token": "access-123",
            "refresh_token": "refresh-123",
            "token_type": "bearer",
            "expires_in": 1800,
        },
    )

    response = client.get(
        "/api/v1/auth/google/callback?code=test-code",
        follow_redirects=False,
    )

    assert response.status_code in {302, 307}
    assert response.headers["location"] == (
        "http://localhost:3100/#/auth/callback"
        "?access_token=access-123&refresh_token=refresh-123"
    )


def test_otp_send_returns_error_when_email_delivery_fails(monkeypatch):
    client = _make_client()

    monkeypatch.setattr(
        auth.otp_service,
        "generate_and_store_otp",
        AsyncMock(return_value=("123456", False)),
    )
    monkeypatch.setattr(
        auth.email_service,
        "send_otp_email",
        AsyncMock(return_value=False),
    )

    response = client.post(
        "/api/v1/auth/otp/send",
        json={"email": "researcher@example.com"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == (
        "Failed to send OTP email. Please verify SMTP settings and try again."
    )
