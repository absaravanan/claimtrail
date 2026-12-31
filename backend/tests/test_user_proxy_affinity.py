from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from services import user_proxy_affinity


class FakeQuery:
    def __init__(self, user):
        self.user = user

    def filter(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self.user


class FakeDB:
    def __init__(self, user):
        self.user = user
        self.commits = 0
        self.rollbacks = 0

    def query(self, *args, **kwargs):
        return FakeQuery(self.user)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        return None


def test_resolve_user_proxy_affinity_creates_and_reuses_seed(monkeypatch):
    user = SimpleNamespace(user_id="user-1", meta={})
    db = FakeDB(user)

    monkeypatch.setattr(user_proxy_affinity, "SessionLocal", lambda: db)

    created = user_proxy_affinity.resolve_user_proxy_affinity("user-1")
    reused = user_proxy_affinity.resolve_user_proxy_affinity("user-1")

    assert created is not None
    assert reused is not None
    assert created["seed"] == reused["seed"]
    assert created["version"] == 1
    assert reused["version"] == 1
    assert db.commits == 1
    assert (
        user.meta[user_proxy_affinity.PROXY_AFFINITY_META_KEY][
            "last_rotation_reason"
        ]
        == "created"
    )


def test_resolve_user_proxy_affinity_rotates_expired_seed(monkeypatch):
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    user = SimpleNamespace(
        user_id="user-1",
        meta={
            user_proxy_affinity.PROXY_AFFINITY_META_KEY: {
                "seed": "old-seed",
                "expires_at": expired_at.isoformat(),
                "version": 3,
            }
        },
    )
    db = FakeDB(user)

    monkeypatch.setattr(user_proxy_affinity, "SessionLocal", lambda: db)

    rotated = user_proxy_affinity.resolve_user_proxy_affinity("user-1")

    assert rotated is not None
    assert rotated["seed"] != "old-seed"
    assert rotated["version"] == 4
    assert rotated["last_rotation_reason"] == "expired"
    assert db.commits == 1


def test_sync_user_proxy_affinity_updates_seed_and_reason(monkeypatch):
    initial_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    user = SimpleNamespace(
        user_id="user-1",
        meta={
            user_proxy_affinity.PROXY_AFFINITY_META_KEY: {
                "seed": "seed-a",
                "expires_at": initial_expires.isoformat(),
                "version": 2,
            }
        },
    )
    db = FakeDB(user)

    monkeypatch.setattr(user_proxy_affinity, "SessionLocal", lambda: db)

    synced = user_proxy_affinity.sync_user_proxy_affinity(
        "user-1",
        seed="seed-b",
        expires_at=(
            datetime.now(timezone.utc) + timedelta(hours=20)
        ).isoformat(),
        rotation_reason="ERR_TUNNEL_CONNECTION_FAILED",
    )

    assert synced is not None
    assert synced["seed"] == "seed-b"
    assert synced["version"] == 3
    assert synced["last_rotation_reason"] == "ERR_TUNNEL_CONNECTION_FAILED"
    assert db.commits == 1


def test_sync_user_proxy_affinity_can_realign_to_saved_profile_authority(
    monkeypatch,
):
    initial_expires = datetime.now(timezone.utc) + timedelta(hours=1)
    user = SimpleNamespace(
        user_id="user-1",
        meta={
            user_proxy_affinity.PROXY_AFFINITY_META_KEY: {
                "seed": "drifted-seed",
                "expires_at": initial_expires.isoformat(),
                "version": 2,
            }
        },
    )
    db = FakeDB(user)

    monkeypatch.setattr(user_proxy_affinity, "SessionLocal", lambda: db)

    synced = user_proxy_affinity.sync_user_proxy_affinity(
        "user-1",
        seed="saved-seed",
        expires_at=(
            datetime.now(timezone.utc) + timedelta(hours=20)
        ).isoformat(),
        rotation_reason="saved_profile_authority",
    )

    assert synced is not None
    assert synced["seed"] == "saved-seed"
    assert synced["last_rotation_reason"] == "saved_profile_authority"
    assert synced["version"] == 3
    assert db.commits == 1
