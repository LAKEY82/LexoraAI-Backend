
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.dependencies import get_current_user
from app.api.v1.endpoints import obligations


client = TestClient(app)


# ---------------------------------------------------------
# Test data
# ---------------------------------------------------------

TEST_USER = {
    "user_id": "user-001",
    "email": "test@example.com",
    "is_active": True,
}

CREATED_AT = datetime.now(timezone.utc)


def make_obligation(
    obligation_id="obligation-001",
    user_id="user-001",
    status="pending",
):
    return {
        "obligation_id": obligation_id,
        "contract_id": "contract-001",
        "analysis_id": "analysis-001",
        "extraction_id": "extraction-001",
        "user_id": user_id,
        "title": "Submit monthly reports",
        "description": "The service provider must submit monthly reports.",
        "responsible_party": "Service Provider",
        "obligation_type": "reporting",
        "trigger_event": "Each calendar month",
        "deadline_type": "relative",
        "deadline_expression": "Within five business days after each month ends",
        "deadline_date": None,
        "frequency": "recurring",
        "frequency_details": "Monthly",
        "source_quote": (
            "The Service Provider shall submit monthly reports "
            "within five business days after each month ends."
        ),
        "source_location": "Section 4.2",
        "status": status,
        "verification": {
            "status": "verified",
            "matched_chunk_indexes": [0],
            "matched_source_locations": ["Section 4.2"],
            "matched_page_numbers": [3],
            "message": "Evidence successfully verified.",
        },
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
    }


def make_obligation_list_result(
    items=None,
    total=None,
    skip=0,
    limit=20,
):
    items = items if items is not None else [make_obligation()]

    return {
        "total": len(items) if total is None else total,
        "skip": skip,
        "limit": limit,
        "obligations": items,
    }


def make_extraction_result():
    return {
        "contract_id": "contract-001",
        "analysis_id": "analysis-001",
        "extraction_id": "extraction-001",
        "total_batches": 2,
        "total_extracted": 3,
        "total_obligations": 1,
        "obligations": [make_obligation()],
    }


def make_completed_analysis():
    return {
        "analysis_id": "analysis-001",
        "contract_id": "contract-001",
        "extraction_id": "extraction-001",
        "user_id": "user-001",
        "status": "completed",
    }


# ---------------------------------------------------------
# Authentication fixture
# ---------------------------------------------------------

@pytest.fixture
def authenticated_client():
    async def override_get_current_user():
        return TEST_USER

    app.dependency_overrides[get_current_user] = (
        override_get_current_user
    )

    yield client

    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------
# GET: Contract obligations
# ---------------------------------------------------------

def test_list_contract_obligations(
    authenticated_client,
    monkeypatch,
):
    result = make_obligation_list_result()

    service_mock = AsyncMock(return_value=result)

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/contracts/contract-001/obligations"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["skip"] == 0
    assert data["limit"] == 20
    assert len(data["obligations"]) == 1
    assert data["obligations"][0]["obligation_id"] == "obligation-001"

    service_mock.assert_awaited_once_with(
        contract_id="contract-001",
        user_id="user-001",
        skip=0,
        limit=20,
        status_filter=None,
    )


def test_list_contract_obligations_supports_pagination_and_status(
    authenticated_client,
    monkeypatch,
):
    result = make_obligation_list_result(
        items=[make_obligation(status="completed")],
        total=15,
        skip=5,
        limit=5,
    )

    service_mock = AsyncMock(return_value=result)

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/contracts/contract-001/obligations",
        params={
            "skip": 5,
            "limit": 5,
            "status": "completed",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 15
    assert data["skip"] == 5
    assert data["limit"] == 5
    assert data["obligations"][0]["status"] == "completed"

    service_mock.assert_awaited_once_with(
        contract_id="contract-001",
        user_id="user-001",
        skip=5,
        limit=5,
        status_filter="completed",
    )


def test_list_contract_obligations_rejects_invalid_status(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/contracts/contract-001/obligations",
        params={"status": "invalid"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid obligation status."

    service_mock.assert_not_awaited()


def test_list_contract_obligations_rejects_invalid_pagination(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/contracts/contract-001/obligations",
        params={"skip": -1},
    )

    assert response.status_code == 422

    service_mock.assert_not_awaited()


def test_list_contract_obligations_returns_404_when_not_found(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock(
        side_effect=obligations.ObligationExtractionError(
            "Contract not found."
        )
    )

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/contracts/unknown-contract/obligations"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Contract not found."


# ---------------------------------------------------------
# GET: Analysis obligations
# ---------------------------------------------------------

def test_list_analysis_obligations(
    authenticated_client,
    monkeypatch,
):
    result = make_obligation_list_result()

    service_mock = AsyncMock(return_value=result)

    monkeypatch.setattr(
        obligations,
        "get_analysis_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/analysis-001/obligations"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["total"] == 1
    assert data["obligations"][0]["analysis_id"] == "analysis-001"

    service_mock.assert_awaited_once_with(
        analysis_id="analysis-001",
        user_id="user-001",
        skip=0,
        limit=20,
        status_filter=None,
    )


def test_list_analysis_obligations_supports_status_filter(
    authenticated_client,
    monkeypatch,
):
    result = make_obligation_list_result(
        items=[make_obligation(status="overdue")],
    )

    service_mock = AsyncMock(return_value=result)

    monkeypatch.setattr(
        obligations,
        "get_analysis_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/analysis-001/obligations",
        params={"status": "overdue"},
    )

    assert response.status_code == 200
    assert response.json()["obligations"][0]["status"] == "overdue"

    service_mock.assert_awaited_once_with(
        analysis_id="analysis-001",
        user_id="user-001",
        skip=0,
        limit=20,
        status_filter="overdue",
    )


def test_list_analysis_obligations_rejects_invalid_status(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "get_analysis_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/analysis-001/obligations",
        params={"status": "cancelled"},
    )

    assert response.status_code == 400

    service_mock.assert_not_awaited()


def test_list_analysis_obligations_returns_404_when_not_found(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock(
        side_effect=obligations.ObligationExtractionError(
            "Analysis not found."
        )
    )

    monkeypatch.setattr(
        obligations,
        "get_analysis_obligations",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/unknown-analysis/obligations"
    )

    assert response.status_code == 404


# ---------------------------------------------------------
# GET: Individual obligation
# ---------------------------------------------------------

def test_retrieve_obligation(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock(
        return_value=make_obligation()
    )

    monkeypatch.setattr(
        obligations,
        "get_obligation_by_id",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/obligations/obligation-001"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["obligation_id"] == "obligation-001"
    assert data["status"] == "pending"
    assert data["verification"]["status"] == "verified"

    service_mock.assert_awaited_once_with(
        obligation_id="obligation-001",
        user_id="user-001",
    )


def test_retrieve_obligation_returns_404_for_inaccessible_record(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock(
        side_effect=obligations.ObligationExtractionError(
            "Obligation not found."
        )
    )

    monkeypatch.setattr(
        obligations,
        "get_obligation_by_id",
        service_mock,
    )

    response = authenticated_client.get(
        "/api/v1/obligations/another-users-obligation"
    )

    assert response.status_code == 404


# ---------------------------------------------------------
# PATCH: Update obligation status
# ---------------------------------------------------------

def test_update_obligation_status(
    authenticated_client,
    monkeypatch,
):
    updated = make_obligation(status="completed")

    service_mock = AsyncMock(return_value=updated)

    monkeypatch.setattr(
        obligations,
        "update_obligation_status",
        service_mock,
    )

    response = authenticated_client.patch(
        "/api/v1/obligations/obligation-001",
        json={"status": "completed"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["obligation_id"] == "obligation-001"
    assert data["status"] == "completed"

    service_mock.assert_awaited_once_with(
        obligation_id="obligation-001",
        user_id="user-001",
        new_status="completed",
    )


def test_update_obligation_status_rejects_invalid_value(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "update_obligation_status",
        service_mock,
    )

    response = authenticated_client.patch(
        "/api/v1/obligations/obligation-001",
        json={"status": "cancelled"},
    )

    assert response.status_code == 422

    service_mock.assert_not_awaited()


def test_update_obligation_status_returns_404_for_inaccessible_record(
    authenticated_client,
    monkeypatch,
):
    service_mock = AsyncMock(
        side_effect=obligations.ObligationExtractionError(
            "Obligation not found."
        )
    )

    monkeypatch.setattr(
        obligations,
        "update_obligation_status",
        service_mock,
    )

    response = authenticated_client.patch(
        "/api/v1/obligations/another-users-obligation",
        json={"status": "completed"},
    )

    assert response.status_code == 404


# ---------------------------------------------------------
# POST: Manual obligations extraction
# ---------------------------------------------------------

def patch_analysis_database(monkeypatch, analysis):
    fake_database = SimpleNamespace(
        analyses=SimpleNamespace(
            find_one=AsyncMock(return_value=analysis)
        )
    )

    monkeypatch.setattr(
        "app.db.session.get_database",
        lambda: fake_database,
    )

    return fake_database


def test_manual_obligations_extraction(
    authenticated_client,
    monkeypatch,
):
    fake_database = patch_analysis_database(
        monkeypatch,
        make_completed_analysis(),
    )

    extraction_mock = AsyncMock(
        return_value=make_extraction_result()
    )

    monkeypatch.setattr(
        obligations,
        "extract_and_store_contract_obligations",
        extraction_mock,
    )

    response = authenticated_client.post(
        "/api/v1/analyses/analysis-001/obligations/extract"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["contract_id"] == "contract-001"
    assert data["analysis_id"] == "analysis-001"
    assert data["total_obligations"] == 1
    assert len(data["obligations"]) == 1

    fake_database.analyses.find_one.assert_awaited_once_with({
        "voided": {"$ne": True},
        "analysis_id": "analysis-001",
        "user_id": "user-001",
    })

    extraction_mock.assert_awaited_once_with(
        contract_id="contract-001",
        analysis_id="analysis-001",
        user_id="user-001",
        expected_extraction_id="extraction-001",
    )


def test_manual_extraction_returns_404_for_missing_analysis(
    authenticated_client,
    monkeypatch,
):
    fake_database = patch_analysis_database(
        monkeypatch,
        None,
    )

    extraction_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "extract_and_store_contract_obligations",
        extraction_mock,
    )

    response = authenticated_client.post(
        "/api/v1/analyses/unknown-analysis/obligations/extract"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Analysis not found."

    extraction_mock.assert_not_awaited()


def test_manual_extraction_rejects_incomplete_analysis(
    authenticated_client,
    monkeypatch,
):
    incomplete_analysis = make_completed_analysis()
    incomplete_analysis["status"] = "processing"

    patch_analysis_database(
        monkeypatch,
        incomplete_analysis,
    )

    extraction_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "extract_and_store_contract_obligations",
        extraction_mock,
    )

    response = authenticated_client.post(
        "/api/v1/analyses/analysis-001/obligations/extract"
    )

    assert response.status_code == 409
    assert "completed analysis" in response.json()["detail"]

    extraction_mock.assert_not_awaited()


def test_manual_extraction_returns_422_when_service_fails(
    authenticated_client,
    monkeypatch,
):
    patch_analysis_database(
        monkeypatch,
        make_completed_analysis(),
    )

    extraction_mock = AsyncMock(
        side_effect=obligations.ObligationExtractionError(
            "Obligation extraction failed."
        )
    )

    monkeypatch.setattr(
        obligations,
        "extract_and_store_contract_obligations",
        extraction_mock,
    )

    response = authenticated_client.post(
        "/api/v1/analyses/analysis-001/obligations/extract"
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Obligation extraction failed."


# ---------------------------------------------------------
# Authentication
# ---------------------------------------------------------

def test_list_contract_obligations_requires_authentication(
    monkeypatch,
):
    service_mock = AsyncMock()

    monkeypatch.setattr(
        obligations,
        "get_contract_obligations",
        service_mock,
    )

    response = client.get(
        "/api/v1/contracts/contract-001/obligations"
    )

    assert response.status_code in (401, 403)

    service_mock.assert_not_awaited()
