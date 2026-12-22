from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.main import app
from app.services import auth_service
from app.services import google_auth_service as service


BASE = "/api/v1/auth/google"
PASSWORD = "correct-horse-123"
VERIFIER = "v" * 43
CHALLENGE = service.pkce_challenge(VERIFIER)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _matches(document, query):
    for key, expected in query.items():
        value = document.get(key)
        if isinstance(expected, dict):
            if "$gt" in expected and not value > expected["$gt"]:
                return False
            if "$lt" in expected and not value < expected["$lt"]:
                return False
        elif value != expected:
            return False
    return True


class FakeCollection:
    def __init__(self, documents=()):
        self.documents = [deepcopy(d) for d in documents]

    def _first(self, query):
        return next((d for d in self.documents if _matches(d, query)), None)

    async def find_one(self, query):
        return deepcopy(self._first(query))

    async def insert_one(self, document):
        self.documents.append(deepcopy(document))

    async def update_one(self, query, update):
        document = self._first(query)
        if document:
            document.update(update["$set"])
        return SimpleNamespace(matched_count=1 if document else 0)

    async def find_one_and_update(self, query, update):
        document = self._first(query)
        before = deepcopy(document)
        if document:
            for key, amount in update["$inc"].items():
                document[key] += amount
        return before

    async def find_one_and_delete(self, query):
        document = self._first(query)
        if document:
            self.documents.remove(document)
        return document

    async def delete_one(self, query):
        document = await self.find_one_and_delete(query)
        return SimpleNamespace(deleted_count=1 if document else 0)


@pytest.fixture
def db(monkeypatch):
    database = SimpleNamespace(
        users=FakeCollection([{
            "user_id": "user-1",
            "name": "Ada Lovelace",
            "email": "ada@lexita.dev",
            "password_hash": hash_password(PASSWORD),
            "is_active": True,
        }]),
        refresh_tokens=FakeCollection(),
        login_codes=FakeCollection(),
    )
    monkeypatch.setattr(service, "get_database", lambda: database)
    monkeypatch.setattr(auth_service, "get_database", lambda: database)
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "client-secret")
    monkeypatch.setattr(
        settings,
        "GOOGLE_REDIRECT_URI",
        "http://testserver/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(settings, "FRONTEND_URL", "http://localhost:3000")
    monkeypatch.setattr(
        service, "_google_signing_key", lambda token: KEY.public_key()
    )
    return database


@pytest.fixture
def client(db):
    return TestClient(app, follow_redirects=False)


def fragment(response):
    address = urlsplit(response.headers["location"])
    assert address.netloc == "localhost:3000"
    assert address.path == "/auth/google"
    return {k: v[0] for k, v in parse_qs(address.fragment).items()}


def start(client):
    response = client.get(f"{BASE}/login", params={"challenge": CHALLENGE})
    assert response.status_code == 303
    query = parse_qs(urlsplit(response.headers["location"]).query)
    return {k: v[0] for k, v in query.items()}


def google(client, monkeypatch, *, key=KEY, state=None, **changes):
    """Go to Google and back with the given identity."""

    sent = start(client)
    now = datetime.now(timezone.utc)
    claims = {
        "iss": "https://accounts.google.com",
        "aud": "client-id",
        "sub": "google-1",
        "email": "grace@lexita.dev",
        "email_verified": True,
        "name": "Grace Hopper",
        "nonce": sent["nonce"],
        "iat": now,
        "exp": now + timedelta(hours=1),
        **changes,
    }

    async def fetch(code, google_verifier):
        assert code == "google-code"
        assert (
            service.pkce_challenge(google_verifier) == sent["code_challenge"]
        )
        return jwt.encode(claims, key, algorithm="RS256")

    monkeypatch.setattr(service, "_fetch_id_token", fetch)
    return fragment(client.get(f"{BASE}/callback", params={
        "code": "google-code",
        "state": state or sent["state"],
    }))


def exchange(client, code, verifier=VERIFIER):
    return client.post(
        f"{BASE}/exchange", json={"code": code, "verifier": verifier}
    )


def me(client, tokens):
    return client.get("/api/v1/auth/me", headers={
        "Authorization": f"Bearer {tokens['access_token']}"
    }).json()


# ---------------- Starting ----------------

def test_login_redirects_to_google(client):
    response = client.get(f"{BASE}/login", params={"challenge": CHALLENGE})

    location = response.headers["location"]
    assert location.startswith("https://accounts.google.com/")
    assert "client-secret" not in location
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_login_without_credentials_says_unavailable(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "")

    response = client.get(f"{BASE}/login", params={"challenge": CHALLENGE})

    assert fragment(response) == {"error": "unavailable"}


def test_login_rejects_bad_challenge(client):
    response = client.get(f"{BASE}/login", params={"challenge": "short"})
    assert response.status_code == 422


# ---------------- New and returning users ----------------

def test_new_user_is_created_and_signed_in(client, db, monkeypatch):
    result = google(client, monkeypatch)
    response = exchange(client, result["code"])

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "signed_in"
    assert me(client, body["tokens"]) == {
        "user_id": db.users.documents[1]["user_id"],
        "name": "Grace Hopper",
        "email": "grace@lexita.dev",
        "is_active": True,
        "has_password": False,
    }
    assert len(db.refresh_tokens.documents) == 1


def test_returning_user_matches_google_id_not_email(client, db, monkeypatch):
    exchange(client, google(client, monkeypatch)["code"])
    result = google(client, monkeypatch, email="new@lexita.dev")

    body = exchange(client, result["code"]).json()

    assert body["email"] == "grace@lexita.dev"
    assert len(db.users.documents) == 2


def test_short_google_name_falls_back_to_email(client, db, monkeypatch):
    google(client, monkeypatch, name="G")
    assert db.users.documents[1]["name"] == "grace"


# ---------------- Rejections at the callback ----------------

@pytest.mark.parametrize("changes", [
    {"aud": "another-app"},
    {"iss": "https://evil.example"},
    {"nonce": "replayed"},
    {"exp": datetime(2020, 1, 1, tzinfo=timezone.utc)},
    {"key": OTHER_KEY},
])
def test_bad_id_token_is_rejected(client, db, monkeypatch, changes):
    assert google(client, monkeypatch, **changes) == {"error": "failed"}
    assert len(db.users.documents) == 1
    assert db.login_codes.documents == []


def test_unverified_email_is_rejected(client, db, monkeypatch):
    result = google(client, monkeypatch, email_verified=False)
    assert result == {"error": "unverified"}
    assert len(db.users.documents) == 1


def test_wrong_state_is_rejected(client, monkeypatch):
    assert google(client, monkeypatch, state="x") == {"error": "expired"}


def test_callback_without_cookie_is_rejected(client):
    sent = start(client)
    client.cookies.clear()
    response = client.get(f"{BASE}/callback", params={
        "code": "google-code", "state": sent["state"]
    })
    assert fragment(response) == {"error": "expired"}


def test_access_token_is_not_accepted_as_cookie(client):
    response = client.get(
        f"{BASE}/callback",
        params={"code": "c", "state": "s"},
        headers={
            "Cookie": f"lexita_google_sign_in={create_access_token('user-1')}"
        },
    )
    assert fragment(response) == {"error": "expired"}


def test_cancelled_at_google(client):
    response = client.get(
        f"{BASE}/callback", params={"error": "access_denied"}
    )
    assert fragment(response) == {"error": "cancelled"}


def test_inactive_user_is_rejected(client, db, monkeypatch):
    db.users.documents[0].update(is_active=False, google_sub="google-1")
    assert google(client, monkeypatch) == {"error": "inactive"}


# ---------------- One-time code ----------------

def test_code_works_once(client, monkeypatch):
    code = google(client, monkeypatch)["code"]
    assert exchange(client, code).status_code == 200
    assert exchange(client, code).status_code == 400


def test_code_needs_the_verifier_of_the_starting_browser(
    client, db, monkeypatch
):
    code = google(client, monkeypatch)["code"]
    assert exchange(client, code, "w" * 43).status_code == 400
    assert db.refresh_tokens.documents == []


def test_expired_code_is_rejected(client, db, monkeypatch):
    code = google(client, monkeypatch)["code"]
    db.login_codes.documents[0]["expires_at"] = datetime(
        2020, 1, 1, tzinfo=timezone.utc
    )
    assert exchange(client, code).status_code == 400


# ---------------- Existing accounts ----------------

def link_token(client, monkeypatch):
    result = google(client, monkeypatch, email="Ada@lexita.dev")
    body = exchange(client, result["code"]).json()
    assert body["status"] == "password_required"
    assert body["tokens"] is None
    return body["link_token"]


def link(client, token, password):
    return client.post(
        f"{BASE}/link", json={"link_token": token, "password": password}
    )


def test_existing_email_needs_password_once(client, db, monkeypatch):
    token = link_token(client, monkeypatch)
    assert db.refresh_tokens.documents == []
    assert "google_sub" not in db.users.documents[0]

    assert link(client, token, "wrong-password").status_code == 400
    response = link(client, token, PASSWORD)
    assert response.status_code == 200
    assert me(client, response.json()["tokens"])["user_id"] == "user-1"
    assert link(client, token, PASSWORD).status_code == 410

    # Next time Google is enough.
    result = google(client, monkeypatch, email="ada@lexita.dev")
    assert exchange(client, result["code"]).json()["status"] == "signed_in"
    assert len(db.users.documents) == 1


def test_link_attempts_are_limited(client, monkeypatch):
    token = link_token(client, monkeypatch)
    for _ in range(service.MAX_LINK_ATTEMPTS):
        assert link(client, token, "wrong-password").status_code == 400
    assert link(client, token, PASSWORD).status_code == 410


def test_login_code_cannot_be_used_to_link(client, monkeypatch):
    code = google(client, monkeypatch, email="ada@lexita.dev")["code"]
    assert link(client, code, PASSWORD).status_code == 410


def test_email_linked_to_another_google_account(client, db, monkeypatch):
    db.users.documents[0]["google_sub"] = "google-other"
    result = google(client, monkeypatch, email="ada@lexita.dev")
    assert result == {"error": "conflict"}


# ---------------- Accounts without a password ----------------

def test_google_account_can_set_a_password_once(client, db, monkeypatch):
    code = google(client, monkeypatch)["code"]
    tokens = exchange(client, code).json()["tokens"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    login = {"email": "grace@lexita.dev", "password": "new-password-456"}

    assert client.post("/api/v1/auth/login", json=login).status_code == 401
    assert client.post(
        "/api/v1/auth/change-password",
        headers=headers,
        json={"current_password": "x", "new_password": "new-password-456"},
    ).status_code == 400

    url = "/api/v1/auth/set-password"
    body = {"new_password": "new-password-456"}
    assert client.post(url, json=body, headers=headers).status_code == 200
    assert verify_password(
        "new-password-456", db.users.documents[1]["password_hash"]
    )
    assert client.post("/api/v1/auth/login", json=login).status_code == 200
    assert me(client, tokens)["has_password"] is True

    assert client.post(url, json=body, headers=headers).status_code == 409
