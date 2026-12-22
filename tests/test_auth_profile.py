from copy import deepcopy
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.core.security import hash_password, verify_password
from app.main import app
from app.services import auth_service as service


OLD_PASSWORD = "old-password-123"
NEW_PASSWORD = "new-password-456"


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = [deepcopy(item) for item in documents or []]

    @staticmethod
    def _matches(document, query):
        return all(document.get(key) == value for key, value in query.items())

    async def find_one(self, query):
        for document in self.documents:
            if self._matches(document, query):
                return deepcopy(document)
        return None

    async def update_one(self, query, update):
        for document in self.documents:
            if self._matches(document, query):
                document.update(update.get("$set", {}))
                return SimpleNamespace(matched_count=1)
        return SimpleNamespace(matched_count=0)

    async def insert_one(self, document):
        self.documents.append(deepcopy(document))

    async def delete_many(self, query):
        kept = [d for d in self.documents if not self._matches(d, query)]
        deleted = len(self.documents) - len(kept)
        self.documents = kept
        return SimpleNamespace(deleted_count=deleted)


class FakeDatabase:
    def __init__(self):
        self.users = FakeCollection([
            {
                "user_id": "user-1",
                "name": "Ada Lovelace",
                "email": "ada@lexita.dev",
                "password_hash": hash_password(OLD_PASSWORD),
                "is_active": True,
            },
            {
                "user_id": "user-2",
                "name": "Other User",
                "email": "other@lexita.dev",
                "password_hash": hash_password(OLD_PASSWORD),
                "is_active": True,
            },
        ])
        self.refresh_tokens = FakeCollection([
            {"user_id": "user-1", "token_hash": "a"},
            {"user_id": "user-1", "token_hash": "b"},
            {"user_id": "user-2", "token_hash": "c"},
        ])


@pytest.fixture
def db(monkeypatch):
    database = FakeDatabase()
    monkeypatch.setattr(service, "get_database", lambda: database)
    return database


@pytest.fixture
def client(db):
    async def current_user():
        return {
            "user_id": "user-1",
            "name": "Ada Lovelace",
            "email": "ada@lexita.dev",
            "is_active": True,
        }

    app.dependency_overrides[get_current_user] = current_user
    yield TestClient(app)
    app.dependency_overrides.pop(get_current_user, None)


def user(db, user_id):
    return next(u for u in db.users.documents if u["user_id"] == user_id)


def tokens_of(db, user_id):
    return [t for t in db.refresh_tokens.documents if t["user_id"] == user_id]


# ---------------- Profile ----------------

def test_update_name(client, db):
    response = client.patch("/api/v1/auth/me", json={"name": "  Ada   King "})

    assert response.status_code == 200
    assert response.json() == {
        "user_id": "user-1",
        "name": "Ada King",
        "email": "ada@lexita.dev",
        "is_active": True,
        "has_password": True,
    }
    assert user(db, "user-1")["name"] == "Ada King"
    assert "updated_at" in user(db, "user-1")
    assert user(db, "user-2")["name"] == "Other User"


@pytest.mark.parametrize("name", ["", " ", "A", "  a  ", "x" * 101])
def test_update_name_rejects_invalid_names(client, db, name):
    response = client.patch("/api/v1/auth/me", json={"name": name})

    assert response.status_code == 422
    assert user(db, "user-1")["name"] == "Ada Lovelace"


def test_update_cannot_change_email(client, db):
    response = client.patch(
        "/api/v1/auth/me",
        json={"name": "Ada", "email": "new@lexita.dev"},
    )

    assert response.status_code == 422
    assert user(db, "user-1")["email"] == "ada@lexita.dev"


# ---------------- Password ----------------

def test_change_password(client, db):
    response = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": OLD_PASSWORD,
            "new_password": NEW_PASSWORD,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["access_token"] and body["refresh_token"]

    stored = user(db, "user-1")["password_hash"]
    assert verify_password(NEW_PASSWORD, stored)
    assert not verify_password(OLD_PASSWORD, stored)

    # Old sessions are signed out; only the new one remains.
    remaining = tokens_of(db, "user-1")
    assert len(remaining) == 1
    assert remaining[0]["token_hash"] not in ("a", "b")

    # Other users are untouched.
    assert len(tokens_of(db, "user-2")) == 1
    assert verify_password(OLD_PASSWORD, user(db, "user-2")["password_hash"])


def test_change_password_rejects_wrong_current_password(client, db):
    before = user(db, "user-1")["password_hash"]

    response = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "not-the-password",
            "new_password": NEW_PASSWORD,
        },
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "The current password is incorrect."
    assert user(db, "user-1")["password_hash"] == before
    assert len(tokens_of(db, "user-1")) == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"current_password": OLD_PASSWORD, "new_password": "short"},
        {"current_password": OLD_PASSWORD, "new_password": OLD_PASSWORD},
        {"current_password": "", "new_password": NEW_PASSWORD},
        {"new_password": NEW_PASSWORD},
    ],
)
def test_change_password_validates_input(client, db, payload):
    before = user(db, "user-1")["password_hash"]

    response = client.post("/api/v1/auth/change-password", json=payload)

    assert response.status_code == 422
    assert user(db, "user-1")["password_hash"] == before


# ---------------- Sign out everywhere ----------------

def test_logout_all_revokes_only_own_sessions(client, db):
    response = client.post("/api/v1/auth/logout-all")

    assert response.status_code == 200
    assert response.json()["revoked_sessions"] == 2
    assert tokens_of(db, "user-1") == []
    assert len(tokens_of(db, "user-2")) == 1


# ---------------- Authentication ----------------

@pytest.mark.parametrize(
    "method, path",
    [
        ("patch", "/api/v1/auth/me"),
        ("post", "/api/v1/auth/change-password"),
        ("post", "/api/v1/auth/logout-all"),
    ],
)
def test_endpoints_require_sign_in(db, method, path):
    response = getattr(TestClient(app), method)(path, json={})

    assert response.status_code in (401, 403)
