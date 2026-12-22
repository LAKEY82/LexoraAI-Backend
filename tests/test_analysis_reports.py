from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_current_user
from app.api.v1.endpoints import analyses as endpoint
from app.main import app
from app.services import analysis_service as service


BASE_TIME = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


# ---------------------------------------------------------
# Minimal in-memory stand-in for the motor collections used
# ---------------------------------------------------------

def _matches(document: dict, query: dict) -> bool:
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
            self.documents.sort(
                key=lambda item: item.get(field),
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
        return self.documents[:length]


class FakeCollection:
    def __init__(self, documents):
        self.documents = documents
        self.find_calls = []

    def find(self, query, projection=None):
        self.find_calls.append((query, projection))
        return FakeCursor(
            item for item in self.documents if _matches(item, query)
        )

    async def count_documents(self, query):
        return sum(1 for item in self.documents if _matches(item, query))


class FakeDatabase:
    def __init__(self, analyses, contracts):
        self.analyses = FakeCollection(analyses)
        self.contracts = FakeCollection(contracts)


def make_analysis(index, status="completed", user_id="user-001", contract_id="contract-001"):
    document = {
        "analysis_id": f"analysis-{index:03d}",
        "contract_id": contract_id,
        "user_id": user_id,
        "status": status,
        "created_at": BASE_TIME + timedelta(minutes=index),
        "completed_at": None,
        "progress": {"current_stage": "queued"},
        "company_context": {
            "company_name": "Acme Ltd",
            "represented_party_name": "Acme Ltd",
            "business_context": "Managed IT services",
        },
        "result": None,
    }
    if status == "completed":
        document["completed_at"] = document["created_at"]
        document["result"] = {
            "risk_summary": {
                "overall_risk_level": "high",
                "highest_risk_score": 20,
                "total_risks": 4,
            },
            "conflict_report": {"total_conflicts": 2},
            "obligations_summary": {"total_obligations": 11},
        }
    return document


CONTRACTS = [
    {"contract_id": "contract-001", "user_id": "user-001", "original_filename": "msa.pdf"},
    {"contract_id": "contract-002", "user_id": "user-001", "original_filename": "nda.docx"},
    {"contract_id": "contract-003", "user_id": "user-002", "original_filename": "secret.pdf"},
]


def use_database(monkeypatch, analyses):
    db = FakeDatabase(analyses, CONTRACTS)
    monkeypatch.setattr(service, "get_database", lambda: db)
    return db


# ---------------------------------------------------------
# Service
# ---------------------------------------------------------

@pytest.mark.anyio
async def test_reports_are_newest_first_with_headline_figures(monkeypatch):
    use_database(monkeypatch, [
        make_analysis(1),
        make_analysis(2, status="processing", contract_id="contract-002"),
    ])

    result = await service.get_user_analysis_reports(user_id="user-001")

    assert result["total"] == 2
    newest, oldest = result["reports"]

    assert newest["analysis_id"] == "analysis-002"
    assert newest["contract_filename"] == "nda.docx"
    assert newest["overall_risk_level"] is None
    assert newest["total_risks"] is None

    assert oldest["contract_filename"] == "msa.pdf"
    assert oldest["company_name"] == "Acme Ltd"
    assert oldest["overall_risk_level"] == "high"
    assert oldest["total_risks"] == 4
    assert oldest["total_conflicts"] == 2
    assert oldest["total_obligations"] == 11


@pytest.mark.anyio
async def test_reports_only_include_the_users_own_analyses(monkeypatch):
    db = use_database(monkeypatch, [
        make_analysis(1),
        make_analysis(2, user_id="user-002", contract_id="contract-003"),
    ])

    result = await service.get_user_analysis_reports(user_id="user-001")

    assert [item["analysis_id"] for item in result["reports"]] == ["analysis-001"]
    # The filename lookup is also scoped to the user.
    contract_query = db.contracts.find_calls[0][0]
    assert contract_query["user_id"] == "user-001"


@pytest.mark.anyio
async def test_in_progress_filter_covers_queued_and_processing(monkeypatch):
    use_database(monkeypatch, [
        make_analysis(1, status="queued"),
        make_analysis(2, status="processing"),
        make_analysis(3, status="completed"),
        make_analysis(4, status="failed"),
    ])

    result = await service.get_user_analysis_reports(
        user_id="user-001",
        status_filter="in_progress",
    )

    assert result["total"] == 2
    assert {item["status"] for item in result["reports"]} == {"queued", "processing"}


@pytest.mark.anyio
async def test_reports_paginate_without_overlap(monkeypatch):
    use_database(monkeypatch, [make_analysis(index) for index in range(5)])

    page_1 = await service.get_user_analysis_reports(user_id="user-001", skip=0, limit=3)
    page_2 = await service.get_user_analysis_reports(user_id="user-001", skip=3, limit=3)

    ids_1 = [item["analysis_id"] for item in page_1["reports"]]
    ids_2 = [item["analysis_id"] for item in page_2["reports"]]

    assert page_1["total"] == page_2["total"] == 5
    assert len(ids_1) == 3 and len(ids_2) == 2
    assert set(ids_1).isdisjoint(ids_2)


@pytest.mark.anyio
async def test_reports_do_not_load_full_results(monkeypatch):
    db = use_database(monkeypatch, [make_analysis(1)])

    await service.get_user_analysis_reports(user_id="user-001")

    projection = db.analyses.find_calls[0][1]
    assert "result" not in projection
    assert projection["result.risk_summary"] == 1


@pytest.mark.anyio
async def test_missing_contract_leaves_filename_empty(monkeypatch):
    use_database(monkeypatch, [make_analysis(1, contract_id="deleted-contract")])

    result = await service.get_user_analysis_reports(user_id="user-001")

    assert result["reports"][0]["contract_filename"] is None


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


def test_list_reports_endpoint(monkeypatch, signed_in):
    report = service._build_report_item(make_analysis(1), {"contract-001": "msa.pdf"})
    mock = AsyncMock(return_value={"total": 1, "skip": 0, "limit": 20, "reports": [report]})
    monkeypatch.setattr(endpoint, "get_user_analysis_reports", mock)

    response = signed_in.get("/api/v1/analyses?status=completed")

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["reports"][0]["contract_filename"] == "msa.pdf"
    assert data["reports"][0]["overall_risk_level"] == "high"
    mock.assert_awaited_once_with(
        user_id="user-001", skip=0, limit=20, status_filter="completed",
    )


@pytest.mark.parametrize(
    "query",
    ["status=unknown", "limit=0", "limit=101", "skip=-1"],
)
def test_list_reports_rejects_invalid_parameters(signed_in, query):
    response = signed_in.get(f"/api/v1/analyses?{query}")
    assert response.status_code == 422


def test_list_reports_requires_authentication():
    response = client.get("/api/v1/analyses")
    assert response.status_code == 401
