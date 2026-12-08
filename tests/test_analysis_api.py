
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.api.dependencies import get_current_user
from app.api.v1.endpoints import analyses


client = TestClient(app)


# ---------------------------------------------------------
# Test data
# ---------------------------------------------------------

TEST_USER = {
    "user_id": "user-001",
    "email": "test@example.com",
    "is_active": True,
}

OTHER_USER = {
    "user_id": "user-002",
    "email": "other@example.com",
    "is_active": True,
}

CREATED_AT = datetime.now(timezone.utc)


def make_analysis_document(
    status="queued",
    user_id="user-001",
):
    return {
        "analysis_id": "analysis-001",
        "contract_id": "contract-001",
        "user_id": user_id,
        "extraction_id": "extraction-001",
        "analysis_type": "full",
        "company_context": {
            "company_name": "Example Company",
            "represented_party_name": "Example Company",
            "business_context": "Software development",
        },
        "status": status,
        "result": None,
        "error": None,
        "created_at": CREATED_AT,
        "updated_at": CREATED_AT,
        "completed_at": None,
    }


def make_analysis_payload(analysis_type="full"):
    return {
        "company_context": {
            "company_name": "Example Company",
            "represented_party_name": "Example Company",
            "business_context": "Software development",
        },
        "analysis_type": analysis_type,
    }


# ---------------------------------------------------------
# Authentication fixture
# ---------------------------------------------------------

@pytest.fixture
def authenticated_client():
    """
    Override JWT authentication for API tests.

    This avoids requiring a real JWT or database user.
    """

    async def override_get_current_user():
        return TEST_USER

    app.dependency_overrides[get_current_user] = (
        override_get_current_user
    )

    yield client

    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------
# POST: Create and schedule analysis
# ---------------------------------------------------------

def test_create_analysis_returns_202_and_schedules_task(
    authenticated_client,
    monkeypatch,
):
    analysis_document = make_analysis_document()

    create_analysis_mock = AsyncMock(
        return_value=analysis_document
    )

    background_task_mock = AsyncMock()

    monkeypatch.setattr(
        analyses,
        "create_contract_analysis",
        create_analysis_mock,
    )

    monkeypatch.setattr(
        analyses,
        "run_contract_analysis",
        background_task_mock,
    )

    response = authenticated_client.post(
        "/api/v1/contracts/contract-001/analyses",
        json=make_analysis_payload(),
    )

    assert response.status_code == 202

    data = response.json()

    assert data["analysis_id"] == "analysis-001"
    assert data["contract_id"] == "contract-001"
    assert data["status"] == "queued"
    assert "scheduled" in data["message"].lower()

    create_analysis_mock.assert_awaited_once_with(
        contract_id="contract-001",
        user_id="user-001",
        company_context=make_analysis_payload()["company_context"],
        analysis_type="full",
    )

    background_task_mock.assert_awaited_once_with(
        analysis_id="analysis-001",
        user_id="user-001",
    )


# ---------------------------------------------------------
# POST: Unsupported analysis type
# ---------------------------------------------------------

def test_create_analysis_rejects_unsupported_type(
    authenticated_client,
    monkeypatch,
):
    create_analysis_mock = AsyncMock()

    monkeypatch.setattr(
        analyses,
        "create_contract_analysis",
        create_analysis_mock,
    )

    response = authenticated_client.post(
        "/api/v1/contracts/contract-001/analyses",
        json=make_analysis_payload(analysis_type="risks"),
    )

    assert response.status_code == 422

    create_analysis_mock.assert_not_awaited()


# ---------------------------------------------------------
# POST: Contract not found
# ---------------------------------------------------------

def test_create_analysis_returns_404_for_missing_contract(
    authenticated_client,
    monkeypatch,
):
    create_analysis_mock = AsyncMock(
        side_effect=analyses.ContractNotFoundError(
            "Contract not found."
        )
    )

    monkeypatch.setattr(
        analyses,
        "create_contract_analysis",
        create_analysis_mock,
    )

    response = authenticated_client.post(
        "/api/v1/contracts/unknown-contract/analyses",
        json=make_analysis_payload(),
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Contract not found."


# ---------------------------------------------------------
# POST: Extraction not completed
# ---------------------------------------------------------

def test_create_analysis_returns_409_for_incomplete_extraction(
    authenticated_client,
    monkeypatch,
):
    create_analysis_mock = AsyncMock(
        side_effect=analyses.ExtractionNotCompletedError(
            "Contract extraction is not completed."
        )
    )

    monkeypatch.setattr(
        analyses,
        "create_contract_analysis",
        create_analysis_mock,
    )

    response = authenticated_client.post(
        "/api/v1/contracts/contract-001/analyses",
        json=make_analysis_payload(),
    )

    assert response.status_code == 409


# ---------------------------------------------------------
# GET: Retrieve completed analysis
# ---------------------------------------------------------

def test_retrieve_completed_analysis(
    authenticated_client,
    monkeypatch,
):
    analysis_document = make_analysis_document(
        status="completed"
    )

    # Must be a complete, valid AnalysisResult: the response
    # schema is strict and forbids missing or extra fields.
    analysis_document["result"] = {
        "contract_id": "contract-001",
        "extraction_id": "extraction-001",
        "analysis_type": "full",
        "understanding": {
            "contract_title": "Software Development Agreement",
            "contract_type": "Service agreement",
            "contract_purpose": "Custom software development",
            "summary": "Example Company develops software for a client.",
            "parties": [
                {
                    "name": "Example Company",
                    "role": "Developer",
                    "description": "Provides development services.",
                }
            ],
            "represented_party": "Example Company",
            "represented_party_role": "Developer",
            "effective_date": None,
            "expiry_date": None,
            "governing_law": None,
            "jurisdiction": None,
            "important_terms": [],
            "main_responsibilities": [],
            "observations": [],
            "risks": [],
            "missing_information": [],
            "overall_explanation": "No significant risks identified.",
            "conflicts": [],
        },
        "evidence_validation": {
            "contract_id": "contract-001",
            "extraction_id": "extraction-001",
            "total_evidence": 0,
            "verified_evidence": 0,
            "unverified_evidence": 0,
            "verification_rate": 0,
            "status_counts": {
                "verified": 0,
                "normalized_match": 0,
                "not_found": 0,
                "invalid_location": 0,
                "ambiguous": 0,
            },
            "evidence": [],
        },
        "risk_summary": {
            "overall_risk_level": "not_assessed",
            "highest_risk_score": None,
            "total_risks": 0,
        },
        "risk_register": {
            "total_risks": 0,
            "total_evidence_items": 0,
            "verified_evidence_items": 0,
            "unverified_evidence_items": 0,
            "total_issues": 0,
            "error_count": 0,
            "warning_count": 0,
            "is_consistent": True,
            "entries": [],
            "issues": [],
        },
        "processing_metadata": {
            "total_batches": 1,
            "successful_batches": 1,
            "total_source_chunks": 3,
            "total_source_blocks": 5,
        },
    }

    analysis_document["completed_at"] = CREATED_AT

    analysis_document["progress"] = {
        "current_stage": "completed",
        "stage_label": "Analysis completed",
        "completed_stages": 5,
        "total_stages": 5,
        "percentage": 100,
        "failed_stage": None,
    }

    get_analysis_mock = AsyncMock(
        return_value=analysis_document
    )

    monkeypatch.setattr(
        analyses,
        "get_analysis_by_id",
        get_analysis_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/analysis-001"
    )

    assert response.status_code == 200

    data = response.json()

    assert data["analysis_id"] == "analysis-001"
    assert data["status"] == "completed"
    assert data["result"]["contract_id"] == "contract-001"
    assert data["completed_at"] is not None
    assert data["progress"]["current_stage"] == "completed"
    assert data["progress"]["percentage"] == 100
    assert "risk_register" in data["result"]
    assert data["result"]["risk_register"]["total_risks"] == 0
    assert data["result"]["risk_register"]["is_consistent"] is True
    get_analysis_mock.assert_awaited_once_with(
        analysis_id="analysis-001",
        user_id="user-001",
    )


# ---------------------------------------------------------
# GET: Prevent access to another user's analysis
# ---------------------------------------------------------

def test_retrieve_other_users_analysis_returns_404(
    authenticated_client,
    monkeypatch,
):
    get_analysis_mock = AsyncMock(
        side_effect=analyses.AnalysisNotFoundError(
            "Analysis not found."
        )
    )

    monkeypatch.setattr(
        analyses,
        "get_analysis_by_id",
        get_analysis_mock,
    )

    response = authenticated_client.get(
        "/api/v1/analyses/another-users-analysis"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Analysis not found."

    get_analysis_mock.assert_awaited_once_with(
        analysis_id="another-users-analysis",
        user_id="user-001",
    )


# ---------------------------------------------------------
# Authentication: Reject unauthenticated request
# ---------------------------------------------------------

def test_create_analysis_requires_authentication(
    monkeypatch,
):
    create_analysis_mock = AsyncMock()

    monkeypatch.setattr(
        analyses,
        "create_contract_analysis",
        create_analysis_mock,
    )

    response = client.post(
        "/api/v1/contracts/contract-001/analyses",
        json=make_analysis_payload(),
    )

    assert response.status_code in (401, 403)

    create_analysis_mock.assert_not_awaited()
