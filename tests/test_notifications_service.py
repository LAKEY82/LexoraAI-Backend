from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.main import app
from app.services import insights_service, notifications_service as service


T0 = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------
# In-memory stand-in for the motor collections used
# ---------------------------------------------------------

def _matches(document, query):
    for key, expected in query.items():
        value = document.get(key)
        if isinstance(expected, dict) and "$in" in expected:
            if value not in expected["$in"]:
                return False
        elif isinstance(expected, dict) and "$ne" in expected:
            if value == expected["$ne"]:
                return False
        elif value != expected:
            return False
    return True


class FakeCursor:
    def __init__(self, documents):
        self.documents = list(documents)

    def sort(self, keys):
        for field, direction in reversed(keys):
            self.documents.sort(key=lambda item: item.get(field), reverse=direction == -1)
        return self

    async def to_list(self, length=None):
        return [deepcopy(item) for item in self.documents[:length]]


class FakeCollection:
    def __init__(self, documents):
        self.documents = documents

    def find(self, query, projection=None):
        return FakeCursor(item for item in self.documents if _matches(item, query))

    async def find_one(self, query, projection=None):
        for item in self.documents:
            if _matches(item, query):
                return deepcopy(item)
        return None

    async def count_documents(self, query):
        return sum(1 for item in self.documents if _matches(item, query))

    async def update_one(self, query, update):
        for item in self.documents:
            if not _matches(item, query):
                continue
            for key, value in update.get("$set", {}).items():
                target = item
                *parents, last = key.split(".")
                for part in parents:
                    target = target.setdefault(part, {})
                target[last] = value
            for key, value in update.get("$addToSet", {}).items():
                values = item.setdefault(key, [])
                if value not in values:
                    values.append(value)
            return


class FakeDatabase:
    def __init__(self):
        self.users = FakeCollection([{"user_id": "user-001"}])
        self.contracts = FakeCollection([
            {"contract_id": "c1", "user_id": "user-001", "original_filename": "msa.pdf"},
            {"contract_id": "c2", "user_id": "user-001", "original_filename": "nda.pdf"},
        ])
        self.analyses = FakeCollection([])
        self.contract_obligations = FakeCollection([])

    def complete(self, analysis_id, contract_id, at, risks=0, obligations=0, seen_tabs=None):
        document = {
            "analysis_id": analysis_id,
            "contract_id": contract_id,
            "user_id": "user-001",
            "status": "completed",
            "created_at": at,
            "completed_at": at,
            "result": {"risk_summary": {"total_risks": risks}},
        }
        if seen_tabs is not None:
            document["seen_tabs"] = seen_tabs
        self.analyses.documents.append(document)
        for index in range(obligations):
            self.contract_obligations.documents.append({
                "obligation_id": f"{analysis_id}-{index}",
                "analysis_id": analysis_id,
                "contract_id": contract_id,
                "user_id": "user-001",
            })


@pytest.fixture
def db(monkeypatch):
    database = FakeDatabase()
    monkeypatch.setattr(service, "get_database", lambda: database)
    monkeypatch.setattr(insights_service, "get_database", lambda: database)
    return database


NOTHING = {"reports": 0, "risks": 0, "obligations": 0}


# ---------------------------------------------------------
# Sidebar counts
# ---------------------------------------------------------

@pytest.mark.anyio
async def test_first_check_starts_from_now_so_old_reports_are_not_announced(db):
    db.complete("a1", "c1", T0 - timedelta(days=3), risks=5, obligations=4)

    assert await service.get_unseen_counts("user-001", now=T0) == NOTHING
    assert set(db.users.documents[0]["seen_at"]) == {"reports", "risks", "obligations"}


@pytest.mark.anyio
async def test_reports_finished_later_are_counted(db):
    await service.get_unseen_counts("user-001", now=T0)
    db.complete("a1", "c1", T0 + timedelta(minutes=5), risks=6, obligations=3)
    db.complete("a2", "c2", T0 + timedelta(minutes=9), risks=2, obligations=1)

    counts = await service.get_unseen_counts("user-001", now=T0 + timedelta(minutes=10))

    assert counts == {"reports": 2, "risks": 8, "obligations": 4}


@pytest.mark.anyio
async def test_opening_a_section_clears_only_that_section(db):
    await service.get_unseen_counts("user-001", now=T0)
    db.complete("a1", "c1", T0 + timedelta(minutes=5), risks=6, obligations=3)

    counts = await service.mark_section_seen(
        "user-001", "risks", now=T0 + timedelta(minutes=10),
    )

    assert counts == {"reports": 1, "risks": 0, "obligations": 3}


@pytest.mark.anyio
async def test_only_the_latest_report_of_a_contract_counts(db):
    await service.get_unseen_counts("user-001", now=T0)
    db.complete("old", "c1", T0 + timedelta(minutes=1), risks=9, obligations=9)
    db.complete("new", "c1", T0 + timedelta(minutes=2), risks=3, obligations=2)

    counts = await service.get_unseen_counts("user-001", now=T0 + timedelta(minutes=5))

    assert counts == {"reports": 1, "risks": 3, "obligations": 2}


@pytest.mark.anyio
async def test_naive_mongo_datetimes_are_treated_as_utc(db):
    await service.get_unseen_counts("user-001", now=T0)
    # Motor returns naive UTC datetimes.
    db.users.documents[0]["seen_at"] = {
        key: T0.replace(tzinfo=None) for key in ("reports", "risks", "obligations")
    }
    db.complete("a1", "c1", (T0 + timedelta(minutes=1)).replace(tzinfo=None), risks=1)

    counts = await service.get_unseen_counts("user-001", now=T0 + timedelta(minutes=2))

    assert counts["reports"] == 1


@pytest.mark.anyio
async def test_deleted_contracts_are_not_counted(db):
    await service.get_unseen_counts("user-001", now=T0)
    db.complete("a1", "gone", T0 + timedelta(minutes=1), risks=4, obligations=2)

    assert await service.get_unseen_counts(
        "user-001", now=T0 + timedelta(minutes=2)
    ) == NOTHING


# ---------------------------------------------------------
# Report tabs
# ---------------------------------------------------------

@pytest.mark.anyio
async def test_opening_a_report_tab_records_it_once(db):
    db.complete("a1", "c1", T0, seen_tabs=[])

    first = await service.mark_report_tab_seen("user-001", "a1", "risks")
    second = await service.mark_report_tab_seen("user-001", "a1", "risks")
    third = await service.mark_report_tab_seen("user-001", "a1", "obligations")

    assert first == second == {"seen_tabs": ["risks"]}
    assert third == {"seen_tabs": ["risks", "obligations"]}
    assert db.analyses.documents[0]["seen_tabs"] == ["risks", "obligations"]


@pytest.mark.anyio
async def test_older_reports_never_get_tab_badges(db):
    db.complete("a1", "c1", T0)  # no seen_tabs field

    assert await service.mark_report_tab_seen("user-001", "a1", "risks") == {
        "seen_tabs": None
    }
    assert "seen_tabs" not in db.analyses.documents[0]


@pytest.mark.anyio
async def test_another_users_report_is_not_found(db):
    db.complete("a1", "c1", T0, seen_tabs=[])

    with pytest.raises(service.ReportNotFoundError):
        await service.mark_report_tab_seen("user-002", "a1", "risks")


# ---------------------------------------------------------
# API
# ---------------------------------------------------------

client = TestClient(app)


@pytest.fixture
def signed_in():
    async def override():
        return {"user_id": "user-001", "email": "test@example.com", "is_active": True}

    app.dependency_overrides[get_current_user] = override
    yield client
    app.dependency_overrides.pop(get_current_user, None)


def test_unseen_and_seen_endpoints(db, signed_in):
    assert signed_in.get("/api/v1/notifications/unseen").json() == NOTHING
    response = signed_in.post("/api/v1/notifications/seen/risks")
    assert response.status_code == 200
    assert response.json() == NOTHING


def test_report_tab_endpoint(db, signed_in):
    db.complete("a1", "c1", T0, seen_tabs=[])

    response = signed_in.post("/api/v1/analyses/a1/seen/conflicts")

    assert response.status_code == 200
    assert response.json() == {"seen_tabs": ["conflicts"]}
    assert signed_in.post("/api/v1/analyses/missing/seen/risks").status_code == 404


@pytest.mark.parametrize(
    "method, path",
    [
        ("post", "/api/v1/notifications/seen/contracts"),
        ("post", "/api/v1/analyses/a1/seen/summary"),
    ],
)
def test_invalid_sections_and_tabs_are_rejected(signed_in, method, path):
    assert getattr(signed_in, method)(path).status_code == 422


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/api/v1/notifications/unseen"),
        ("post", "/api/v1/notifications/seen/risks"),
        ("post", "/api/v1/analyses/a1/seen/risks"),
    ],
)
def test_notifications_require_authentication(method, path):
    assert getattr(client, method)(path).status_code == 401
