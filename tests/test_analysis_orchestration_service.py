
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import app.services.analysis_orchestration_service as orchestration


class FakeCollection:
    """Small in-memory MongoDB collection for orchestration tests."""

    def __init__(self, documents=None):
        self.documents = documents or []

    async def find_one(self, query):
        for document in self.documents:
            if all(document.get(key) == value for key, value in query.items()):
                return deepcopy(document)
        return None

    async def update_one(self, query, update):
        for document in self.documents:
            if all(document.get(key) == value for key, value in query.items()):
                document.update(deepcopy(update.get("$set", {})))
                return SimpleNamespace(modified_count=1)

        return SimpleNamespace(modified_count=0)


class FakeDatabase:
    def __init__(self, analysis, contract):
        self.analyses = FakeCollection([analysis])
        self.contracts = FakeCollection([contract])


def make_documents(status="queued", extraction_id="extraction-001"):
    analysis = {
        "analysis_id": "analysis-001",
        "contract_id": "contract-001",
        "user_id": "user-001",
        "extraction_id": extraction_id,
        "analysis_type": "full",
        "company_context": {
            "company_name": "Example Company",
            "represented_party_name": "Example Company",
            "business_context": "Software development",
        },
        "status": status,
        "result": None,
        "error": None,
        "completed_at": None,
    }

    contract = {
        "contract_id": "contract-001",
        "user_id": "user-001",
        "extraction": {
            "status": "completed",
            "extraction_id": extraction_id,
        },
    }

    return analysis, contract


def configure_successful_pipeline(monkeypatch):
    batch_analysis = {
        "contract_id": "contract-001",
        "extraction_id": "extraction-001",
        "original_filename": "contract.pdf",
        "total_batches": 1,
        "successful_batches": 1,
        "total_source_chunks": 3,
        "total_source_blocks": 5,
        "results": [{"batch_index": 0}],
    }

    understanding = {
        "risks": [],
        "important_terms": [],
        "observations": [],
        "conflicts": [],
    }

    evidence_validation = {
        "total_evidence": 0,
        "verified": 0,
    }

    monkeypatch.setattr(
        orchestration,
        "analyze_understanding_batches",
        AsyncMock(return_value=batch_analysis),
    )

    monkeypatch.setattr(
        orchestration,
        "synthesize_contract_understanding",
        AsyncMock(return_value=understanding),
    )

    monkeypatch.setattr(
        orchestration,
        "validate_contract_evidence",
        AsyncMock(return_value=evidence_validation),
    )

    monkeypatch.setattr(
        orchestration,
        "attach_risk_evidence_verification",
        Mock(return_value=understanding),
    )

    monkeypatch.setattr(
        orchestration,
        "score_contract_risks",
        Mock(return_value=[]),
    )

    monkeypatch.setattr(
        orchestration,
        "calculate_overall_risk_level",
        Mock(return_value={"overall_risk_level": "not_assessed"}),
    )


@pytest.mark.anyio
async def test_run_contract_analysis_successfully(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)
    configure_successful_pipeline(monkeypatch)

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "completed"
    assert result["error"] is None
    assert result["result"]["contract_id"] == "contract-001"
    assert result["result"]["extraction_id"] == "extraction-001"
    assert result["result"]["processing_metadata"]["total_batches"] == 1
    assert result["completed_at"] is not None


@pytest.mark.anyio
async def test_run_contract_analysis_records_pipeline_failure(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)

    monkeypatch.setattr(
        orchestration,
        "analyze_understanding_batches",
        AsyncMock(side_effect=RuntimeError("Simulated batch failure")),
    )

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "failed"
    assert "batch understanding" in result["error"]
    assert result["completed_at"] is None


@pytest.mark.anyio
async def test_run_contract_analysis_rejects_changed_extraction(monkeypatch):
    analysis, contract = make_documents(
        extraction_id="extraction-001"
    )

    contract["extraction"]["extraction_id"] = "extraction-002"

    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "failed"
    assert "contract verification" in result["error"]


@pytest.mark.anyio
async def test_run_contract_analysis_rejects_missing_analysis(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)

    with pytest.raises(orchestration.AnalysisNotFoundError):
        await orchestration.run_contract_analysis(
            analysis_id="unknown-analysis",
            user_id="user-001",
        )


@pytest.mark.anyio
async def test_run_contract_analysis_rejects_already_processing(monkeypatch):
    analysis, contract = make_documents(status="processing")
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)

    with pytest.raises(orchestration.AnalysisAlreadyProcessingError):
        await orchestration.run_contract_analysis(
            analysis_id="analysis-001",
            user_id="user-001",
        )
