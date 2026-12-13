from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.main import app
from app.services import analysis_service, insights_service as service


TODAY = date(2026, 12, 13)
BASE_TIME = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------
# In-memory stand-in for the motor collections used
# ---------------------------------------------------------

def _value_matches(value, expected) -> bool:
    if not isinstance(expected, dict):
        return value == expected
    for operator, operand in expected.items():
        if operator == "$in" and value not in operand:
            return False
        if operator == "$nin" and value in operand:
            return False
        if operator in ("$lt", "$lte", "$gt", "$gte"):
            if value is None:
                return False
            if operator == "$lt" and not value < operand:
                return False
            if operator == "$lte" and not value <= operand:
                return False
            if operator == "$gt" and not value > operand:
                return False
            if operator == "$gte" and not value >= operand:
                return False
    return True


def _matches(document, query) -> bool:
    return all(
        _value_matches(document.get(key), expected)
        for key, expected in query.items()
    )


class FakeCursor:
    def __init__(self, documents):
        self.documents = list(documents)

    def sort(self, keys):
        for field, direction in reversed(keys):
            self.documents.sort(
                key=lambda item: (item.get(field) is None, item.get(field)),
                reverse=direction == -1,
            )
        return self

    def skip(self, count):
        self.documents = self.documents[count:]
        return self

    def limit(self, count):
        self.documents = self.documents[:count]
        return self

    async def to_list(self, length=None):
        return [dict(item) for item in self.documents[:length]]


class FakeCollection:
    def __init__(self, documents):
        self.documents = documents

    def find(self, query, projection=None):
        return FakeCursor(item for item in self.documents if _matches(item, query))

    async def count_documents(self, query):
        return sum(1 for item in self.documents if _matches(item, query))


class FakeDatabase:
    def __init__(self, contracts, analyses, obligations):
        self.contracts = FakeCollection(contracts)
        self.analyses = FakeCollection(analyses)
        self.contract_obligations = FakeCollection(obligations)


# ---------------------------------------------------------
# Test data
# ---------------------------------------------------------

def contract(contract_id, filename, status="extracted", user_id="user-001"):
    return {
        "contract_id": contract_id,
        "user_id": user_id,
        "original_filename": filename,
        "status": status,
    }


def analysis(analysis_id, contract_id, minutes, status="completed",
             level="high", score=20, risks=3, conflicts=1, user_id="user-001"):
    return {
        "analysis_id": analysis_id,
        "contract_id": contract_id,
        "user_id": user_id,
        "status": status,
        "created_at": BASE_TIME + timedelta(minutes=minutes),
        "completed_at": None,
        "progress": {},
        "company_context": {"company_name": "Acme", "represented_party_name": "Acme"},
        "result": {
            "risk_summary": {
                "overall_risk_level": level,
                "highest_risk_score": score,
                "total_risks": risks,
            },
            "conflict_report": {"total_conflicts": conflicts},
        } if status == "completed" else None,
    }


def obligation(obligation_id, analysis_id, contract_id, deadline_date=None,
               deadline_type="fixed_date", status="pending",
               obligation_type="payment", user_id="user-001"):
    return {
        "obligation_id": obligation_id,
        "contract_id": contract_id,
        "analysis_id": analysis_id,
        "extraction_id": "extraction-001",
        "user_id": user_id,
        "title": f"Obligation {obligation_id}",
        "description": "The customer must pay the invoice.",
        "responsible_party": "Customer",
        "obligation_type": obligation_type,
        "trigger_event": None,
        "deadline_type": deadline_type,
        "deadline_expression": (
            "within 30 days of invoice" if deadline_type == "relative" else None
        ),
        "deadline_date": deadline_date,
        "frequency": "one_time",
        "frequency_details": None,
        "source_quote": "The customer shall pay within 30 days.",
        "source_location": "Clause 4.2",
        "status": status,
        "verification": {"status": "verified"},
        "created_at": BASE_TIME,
        "updated_at": BASE_TIME,
        "fingerprint": f"fp-{obligation_id}",
        "_id": f"mongo-{obligation_id}",
    }


def days(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def build_database():
    contracts = [
        contract("c1", "msa.pdf"),
        contract("c2", "nda.docx"),
        contract("c3", "scan.pdf", status="needs_ocr"),
        contract("other", "secret.pdf", user_id="user-002"),
    ]
    analyses = [
        # c1 was analysed twice: only a2 (newest) counts.
        analysis("a1", "c1", 1, level="low", score=2, risks=1, conflicts=0),
        analysis("a2", "c1", 5, level="critical", score=25, risks=6, conflicts=2),
        analysis("a3", "c2", 3, level="moderate", score=9, risks=2, conflicts=0),
        analysis("a4", "c2", 9, status="processing"),
        analysis("a5", "c3", 2, status="failed"),
        analysis("x1", "other", 1, user_id="user-002"),
    ]
    obligations = [
        # Stale copy from the older analysis of c1: must be ignored.
        obligation("old", "a1", "c1", days(1)),
        obligation("o-overdue", "a2", "c1", days(-3)),
        obligation("o-today", "a2", "c1", days(0)),
        obligation("o-week", "a2", "c1", days(6), obligation_type="reporting"),
        obligation("o-month", "a3", "c2", days(20)),
        obligation("o-later", "a3", "c2", days(200)),
        obligation("o-done", "a3", "c2", days(2), status="completed"),
        obligation("o-relative", "a2", "c1", deadline_type="relative"),
        obligation("o-none", "a3", "c2", deadline_type="not_specified"),
        obligation("o-flagged", "a3", "c2", days(40), status="overdue"),
        obligation("x-o", "x1", "other", days(1), user_id="user-002"),
    ]
    return FakeDatabase(contracts, analyses, obligations)


@pytest.fixture
def db(monkeypatch):
    database = build_database()
    monkeypatch.setattr(service, "get_database", lambda: database)
    monkeypatch.setattr(analysis_service, "get_database", lambda: database)
    return database


def ids(result):
    return [item["obligation_id"] for item in result["deadlines"]]


# ---------------------------------------------------------
# Deadlines
# ---------------------------------------------------------

@pytest.mark.anyio
async def test_dated_deadlines_are_soonest_first_from_latest_analyses(db):
    result = await service.get_deadlines(user_id="user-001", today=TODAY)

    assert ids(result) == [
        "o-overdue", "o-today", "o-week", "o-month", "o-flagged", "o-later",
    ]
    assert "old" not in ids(result)
    assert "x-o" not in ids(result)


@pytest.mark.anyio
async def test_deadline_items_carry_contract_and_days_remaining(db):
    result = await service.get_deadlines(user_id="user-001", today=TODAY)
    items = {item["obligation_id"]: item for item in result["deadlines"]}

    assert items["o-overdue"]["contract_filename"] == "msa.pdf"
    assert items["o-overdue"]["days_remaining"] == -3
    assert items["o-overdue"]["is_overdue"] is True
    assert items["o-today"]["days_remaining"] == 0
    assert items["o-today"]["is_overdue"] is False
    # Marked overdue by the user even though the date is ahead.
    assert items["o-flagged"]["is_overdue"] is True
    assert "fingerprint" not in items["o-today"]
    assert "_id" not in items["o-today"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("view", "expected"),
    [
        ("overdue", ["o-overdue"]),
        ("next_7", ["o-today", "o-week"]),
        ("next_30", ["o-today", "o-week", "o-month"]),
        ("next_90", ["o-today", "o-week", "o-month", "o-flagged"]),
        ("later", ["o-later"]),
    ],
)
async def test_deadline_windows(db, view, expected):
    result = await service.get_deadlines(user_id="user-001", view=view, today=TODAY)
    assert ids(result) == expected
    assert result["total"] == len(expected)


@pytest.mark.anyio
async def test_deadline_counts_cover_every_window(db):
    result = await service.get_deadlines(user_id="user-001", today=TODAY)

    assert result["counts"] == {
        "overdue": 1,
        "next_7": 2,
        "next_30": 3,
        "next_90": 4,
        "later": 1,
        "all": 6,
        "relative": 1,
    }


@pytest.mark.anyio
async def test_closed_obligations_are_hidden_unless_requested(db):
    hidden = await service.get_deadlines(user_id="user-001", today=TODAY)
    shown = await service.get_deadlines(
        user_id="user-001", include_closed=True, today=TODAY,
    )

    assert "o-done" not in ids(hidden)
    assert "o-done" in ids(shown)


@pytest.mark.anyio
async def test_relative_deadlines_are_listed_separately(db):
    result = await service.get_deadlines(
        user_id="user-001", kind="relative", today=TODAY,
    )

    assert ids(result) == ["o-relative"]
    assert result["deadlines"][0]["days_remaining"] is None
    assert result["deadlines"][0]["is_overdue"] is False


@pytest.mark.anyio
async def test_deadlines_paginate(db):
    page_1 = await service.get_deadlines(user_id="user-001", limit=4, today=TODAY)
    page_2 = await service.get_deadlines(user_id="user-001", skip=4, limit=4, today=TODAY)

    assert page_1["total"] == page_2["total"] == 6
    assert ids(page_1) + ids(page_2) == [
        "o-overdue", "o-today", "o-week", "o-month", "o-flagged", "o-later",
    ]


@pytest.mark.anyio
async def test_user_without_analyses_gets_empty_deadlines(db):
    result = await service.get_deadlines(user_id="nobody", today=TODAY)

    assert result["total"] == 0
    assert result["deadlines"] == []
    assert result["counts"]["all"] == 0


# ---------------------------------------------------------
# Dashboard
# ---------------------------------------------------------

@pytest.mark.anyio
async def test_dashboard_contract_and_analysis_counts(db):
    result = await service.get_dashboard(user_id="user-001", today=TODAY)

    assert result["contracts"] == {
        "total": 3,
        "analysed": 2,
        "not_analysed": 1,
        "needs_attention": 1,
    }
    assert result["analyses"] == {
        "total": 5,
        "completed": 3,
        "in_progress": 1,
        "failed": 1,
    }


@pytest.mark.anyio
async def test_dashboard_risk_uses_latest_report_per_contract(db):
    risk = (await service.get_dashboard(user_id="user-001", today=TODAY))["risk"]

    assert risk["distribution"] == {
        "critical": 1,
        "high": 0,
        "moderate": 1,
        "low": 0,
        "not_assessed": 0,
    }
    assert risk["total_risks"] == 8
    assert risk["total_conflicts"] == 2
    assert [item["contract_filename"] for item in risk["riskiest_contracts"]] == [
        "msa.pdf",
        "nda.docx",
    ]
    assert risk["riskiest_contracts"][0]["analysis_id"] == "a2"


@pytest.mark.anyio
async def test_dashboard_obligation_figures(db):
    obligations = (
        await service.get_dashboard(user_id="user-001", today=TODAY)
    )["obligations"]

    assert obligations["total"] == 9
    assert obligations["by_status"] == {
        "pending": 7,
        "completed": 1,
        "overdue": 1,
        "waived": 0,
    }
    assert obligations["by_type"] == {"payment": 8, "reporting": 1}
    assert obligations["overdue"] == 2
    assert obligations["due_next_7"] == 2
    assert obligations["due_next_30"] == 3
    assert obligations["relative_deadlines"] == 1


@pytest.mark.anyio
async def test_dashboard_lists_next_deadlines_and_recent_reports(db):
    result = await service.get_dashboard(user_id="user-001", today=TODAY)

    assert [item["obligation_id"] for item in result["upcoming_deadlines"]] == [
        "o-overdue", "o-today", "o-week", "o-month", "o-flagged",
    ]
    assert [item["analysis_id"] for item in result["recent_reports"]] == [
        "a4", "a2", "a3", "a5", "a1",
    ]


@pytest.mark.anyio
async def test_dashboard_for_new_user_is_empty(db):
    result = await service.get_dashboard(user_id="nobody", today=TODAY)

    assert result["contracts"]["total"] == 0
    assert result["obligations"]["total"] == 0
    assert result["upcoming_deadlines"] == []
    assert result["recent_reports"] == []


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


def test_dashboard_endpoint(db, signed_in):
    response = signed_in.get("/api/v1/dashboard?today=2026-12-13")

    assert response.status_code == 200
    data = response.json()
    assert data["today"] == "2026-12-13"
    assert data["contracts"]["total"] == 3
    assert data["upcoming_deadlines"][0]["contract_filename"] == "msa.pdf"


def test_deadlines_endpoint(db, signed_in):
    response = signed_in.get(
        "/api/v1/deadlines?view=next_30&today=2026-12-13&limit=2"
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 3
    assert [item["obligation_id"] for item in data["deadlines"]] == ["o-today", "o-week"]
    assert data["counts"]["overdue"] == 1


@pytest.mark.parametrize(
    "query",
    ["view=soon", "kind=other", "limit=0", "limit=101", "skip=-1", "today=tomorrow"],
)
def test_deadlines_endpoint_rejects_invalid_parameters(signed_in, query):
    assert signed_in.get(f"/api/v1/deadlines?{query}").status_code == 422


@pytest.mark.parametrize("path", ["/api/v1/dashboard", "/api/v1/deadlines"])
def test_insights_require_authentication(path):
    assert client.get(path).status_code == 401
