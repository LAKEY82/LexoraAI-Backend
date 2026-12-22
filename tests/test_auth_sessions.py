from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import hash_password, hash_refresh_token
from app.main import app
from app.services import auth_service as service


PASSWORD = "correct-horse-123"
NOW = datetime.now(timezone.utc)


def _matches(document, query):
    for key, expected in query.items():
        value = document.get(key)
        if isinstance(expected, dict):
            for op, operand in expected.items():
                if op == "$gt" and not (value is not None and value > operand):
                    return False
                if op == "$ne" and value == operand:
                    return False
                if op == "$in" and value not in operand:
                    return False
        elif value != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self, length=None):
        return self.documents[:length]


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = [deepcopy(d) for d in documents or []]

    async def find_one(self, query):
        return next(
            (deepcopy(d) for d in self.documents if _matches(d, query)),
            None,
        )

    def find(self, query):
        return FakeCursor(
            [deepcopy(d) for d in self.documents if _matches(d, query)]
        )

    async def insert_one(self, document):
        self.documents.append(deepcopy(document))

    async def update_one(self, query, update):
        for document in self.documents:
            if _matches(document, query):
                document.update(update.get("$set", {}))
                break

    async def find_one_and_delete(self, query):
        for index, document in enumerate(self.documents):
            if _matches(document, query):
                return self.documents.pop(index)
        return None

    async def delete_many(self, query):
        kept = [d for d in self.documents if not _matches(d, query)]
        deleted = len(self.documents) - len(kept)
        self.documents = kept
        return SimpleNamespace(deleted_count=deleted)


def legacy_token(user_id, raw, last_used=None):
    # A sign-in stored before sessions were recorded.
    return {
        "user_id": user_id,
        "token_hash": hash_refresh_token(raw),
        "created_at": last_used or NOW - timedelta(days=2),
        "expires_at": NOW + timedelta(days=5),
    }


@pytest.fixture
def db(monkeypatch):
    database = SimpleNamespace(
        users=FakeCollection([
            {
                "user_id": "user-1",
                "name": "Ada Lovelace",
                "email": "ada@lexita.dev",
                "password_hash": hash_password(PASSWORD),
                "is_active": True,
            },
            {
                "user_id": "user-2",
                "name": "Other",
                "email": "other@lexita.dev",
                "password_hash": hash_password(PASSWORD),
                "is_active": True,
            },
        ]),
        refresh_tokens=FakeCollection(),
    )
    monkeypatch.setattr(service, "get_database", lambda: database)
    return database


client = TestClient(app)


def login(user_agent, email="ada@lexita.dev"):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"User-Agent": user_agent},
    )
    assert response.status_code == 200
    return response.json()


def auth(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def sid(tokens):
    payload = jwt.decode(
        tokens["access_token"],
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    return payload.get("sid")


def tokens_of(db, user_id):
    return [t for t in db.refresh_tokens.documents if t["user_id"] == user_id]


# ---------------- Recording sign-ins ----------------

def test_login_records_the_device(db):
    tokens = login("Mozilla/5.0 (Windows NT 10.0) Chrome/131.0")

    [stored] = tokens_of(db, "user-1")
    assert stored["session_id"] == sid(tokens)
    assert stored["user_agent"] == "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0"
    assert stored["ip_address"] == "testclient"
    assert stored["signed_in_at"] == stored["last_used_at"]


def test_each_login_is_a_separate_device(db):
    first = login("Browser A")
    second = login("Browser B")

    assert sid(first) != sid(second)
    assert len(tokens_of(db, "user-1")) == 2


def test_refresh_keeps_the_same_device(db):
    tokens = login("Browser A")
    [before] = tokens_of(db, "user-1")

    response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
        headers={"User-Agent": "Browser A v2"},
    )

    assert response.status_code == 200
    renewed = response.json()
    [after] = tokens_of(db, "user-1")
    assert sid(renewed) == sid(tokens)
    assert after["session_id"] == before["session_id"]
    assert after["signed_in_at"] == before["signed_in_at"]
    assert after["last_used_at"] >= before["last_used_at"]
    assert after["user_agent"] == "Browser A v2"
    assert after["token_hash"] != before["token_hash"]


def test_refreshing_an_older_sign_in_gives_it_a_session(db):
    db.refresh_tokens.documents.append(
        legacy_token("user-1", "legacy-refresh-token-value")
    )

    response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": "legacy-refresh-token-value"},
    )

    assert response.status_code == 200
    assert sid(response.json())
    [stored] = tokens_of(db, "user-1")
    assert stored["session_id"] == sid(response.json())


# ---------------- Listing devices ----------------

def test_list_devices_current_first_then_most_recent(db):
    older = login("Browser A")
    newer = login("Browser B")
    current = login("Browser C")
    for token in db.refresh_tokens.documents:
        if token["session_id"] == sid(older):
            token["last_used_at"] = NOW - timedelta(days=3)
        if token["session_id"] == sid(newer):
            token["last_used_at"] = NOW - timedelta(hours=1)
        if token["session_id"] == sid(current):
            token["last_used_at"] = NOW - timedelta(days=4)

    response = client.get("/api/v1/auth/sessions", headers=auth(current))

    assert response.status_code == 200
    body = response.json()
    assert body["current_identified"] is True
    agents = [s["user_agent"] for s in body["sessions"]]
    assert agents == ["Browser C", "Browser B", "Browser A"]
    assert [s["current"] for s in body["sessions"]] == [True, False, False]


def test_list_devices_excludes_other_users_and_expired(db):
    mine = login("Mine")
    login("Theirs", email="other@lexita.dev")
    expired = legacy_token("user-1", "expired-refresh-token-1")
    expired["expires_at"] = NOW - timedelta(minutes=1)
    db.refresh_tokens.documents.append(expired)

    body = client.get("/api/v1/auth/sessions", headers=auth(mine)).json()

    assert [s["user_agent"] for s in body["sessions"]] == ["Mine"]


def test_list_devices_includes_older_sign_ins(db):
    mine = login("Mine")
    db.refresh_tokens.documents.append(
        legacy_token("user-1", "legacy-refresh-token-2")
    )

    sessions = client.get(
        "/api/v1/auth/sessions", headers=auth(mine)
    ).json()["sessions"]

    assert len(sessions) == 2
    legacy = sessions[1]
    assert legacy["session_id"].startswith("legacy-")
    assert legacy["user_agent"] is None
    assert legacy["signed_in_at"] is not None
    assert legacy["current"] is False


# ---------------- Signing devices out ----------------

def test_sign_out_one_device(db):
    current = login("Current")
    other = login("Other")

    response = client.delete(
        f"/api/v1/auth/sessions/{sid(other)}", headers=auth(current)
    )

    assert response.status_code == 200
    assert response.json()["current"] is False
    assert [t["session_id"] for t in tokens_of(db, "user-1")] == [sid(current)]

    # The signed-out device can no longer renew its tokens.
    response = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": other["refresh_token"]},
    )
    assert response.status_code == 401


def test_sign_out_this_device_is_reported(db):
    current = login("Current")

    response = client.delete(
        f"/api/v1/auth/sessions/{sid(current)}", headers=auth(current)
    )

    assert response.json()["current"] is True
    assert tokens_of(db, "user-1") == []


def test_cannot_sign_out_another_users_device(db):
    mine = login("Mine")
    theirs = login("Theirs", email="other@lexita.dev")

    response = client.delete(
        f"/api/v1/auth/sessions/{sid(theirs)}", headers=auth(mine)
    )

    assert response.status_code == 404
    assert len(tokens_of(db, "user-2")) == 1


def test_sign_out_an_older_sign_in(db):
    mine = login("Mine")
    db.refresh_tokens.documents.append(
        legacy_token("user-1", "legacy-refresh-token-3")
    )
    sessions = client.get(
        "/api/v1/auth/sessions", headers=auth(mine)
    ).json()["sessions"]

    response = client.delete(
        f"/api/v1/auth/sessions/{sessions[1]['session_id']}",
        headers=auth(mine),
    )

    assert response.status_code == 200
    assert [t["session_id"] for t in tokens_of(db, "user-1")] == [sid(mine)]


def test_sign_out_all_other_devices(db):
    current = login("Current")
    login("Other")
    db.refresh_tokens.documents.append(
        legacy_token("user-1", "legacy-refresh-token-4")
    )
    login("Theirs", email="other@lexita.dev")

    response = client.post(
        "/api/v1/auth/sessions/revoke-others", headers=auth(current)
    )

    assert response.status_code == 200
    assert response.json()["revoked_sessions"] == 2
    assert [t["session_id"] for t in tokens_of(db, "user-1")] == [sid(current)]
    assert len(tokens_of(db, "user-2")) == 1


def test_sign_out_others_needs_an_identified_device(db):
    login("Other")
    # An access token issued before sessions were recorded has no sid.
    old_access = service.create_access_token("user-1")

    response = client.post(
        "/api/v1/auth/sessions/revoke-others",
        headers={"Authorization": f"Bearer {old_access}"},
    )

    assert response.status_code == 409
    assert len(tokens_of(db, "user-1")) == 1


# ---------------- Password change keeps this device ----------------

def test_password_change_keeps_this_device_and_signs_out_others(db):
    current = login("Current")
    login("Other")
    [signed_in_at] = [
        t["signed_in_at"]
        for t in tokens_of(db, "user-1")
        if t["session_id"] == sid(current)
    ]

    response = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": "new-pass-4567"},
        headers={**auth(current), "User-Agent": "Current"},
    )

    assert response.status_code == 200
    assert sid(response.json()) == sid(current)
    [remaining] = tokens_of(db, "user-1")
    assert remaining["session_id"] == sid(current)
    assert remaining["signed_in_at"] == signed_in_at


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/api/v1/auth/sessions"),
        ("delete", "/api/v1/auth/sessions/abc"),
        ("post", "/api/v1/auth/sessions/revoke-others"),
    ],
)
def test_device_endpoints_require_sign_in(db, method, path):
    response = getattr(client, method)(path)

    assert response.status_code in (401, 403)
