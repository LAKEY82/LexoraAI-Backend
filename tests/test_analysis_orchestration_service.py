
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import TypeAdapter

import app.services.analysis_orchestration_service as orchestration
from app.schemas.analysis_results import AnalysisResult
from app.services import lifecycle_service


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


def configure_successful_pipeline(
    monkeypatch,
    cross_batch_conflicts=None,
):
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
        "detect_cross_batch_conflicts",
        AsyncMock(
            return_value=cross_batch_conflicts or []
        ),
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

    monkeypatch.setattr(
        orchestration,
        "extract_and_store_contract_obligations",
        AsyncMock(return_value={
            "contract_id": "contract-001",
            "analysis_id": "analysis-001",
            "extraction_id": "extraction-001",
            "total_batches": 1,
            "total_extracted": 0,
            "total_obligations": 0,
            "obligations": [],
        }),
    )

    monkeypatch.setattr(
        orchestration,
        "extract_and_store_contract_lifecycle",
        AsyncMock(return_value={
            "contract_id": "contract-001",
            "analysis_id": "analysis-001",
            "extraction_id": "extraction-001",
            "total_batches": 1,
            "total_extracted": 3,
            "total_records": 3,
            "records": [],
        }),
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
    assert result["result"]["risk_register"]["total_risks"] == 0
    assert result["result"]["risk_register"]["is_consistent"] is True
    assert result["result"]["risk_register"]["entries"] == []
    assert result["result"]["risk_register"]["issues"] == []

    # Verify Conflict Intelligence generation.
    conflict_report = result["result"]["conflict_report"]

    assert conflict_report["total_conflicts"] == 0
    assert conflict_report["total_claims"] == 0
    assert conflict_report["verified_claims"] == 0
    assert conflict_report["unverified_claims"] == 0
    assert conflict_report["unresolved_conflicts"] == 0
    assert conflict_report["total_issues"] == 0
    assert conflict_report["error_count"] == 0
    assert conflict_report["warning_count"] == 0
    assert conflict_report["is_consistent"] is True
    assert conflict_report["entries"] == []
    assert conflict_report["issues"] == []
    # Verify automatic obligations extraction.
    assert result["result"]["obligations_summary"] == {
        "total_obligations": 0,
        "total_batches": 1,
    }
    # Verify eight-stage progress.
    assert result["progress"]["completed_stages"] == 8
    assert result["progress"]["total_stages"] == 8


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
async def test_run_contract_analysis_persists_reports(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(
        orchestration,
        "get_database",
        lambda: db,
    )

    configure_successful_pipeline(monkeypatch)

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    # Verify analysis completion.
    assert result["status"] == "completed"
    assert result["error"] is None
    assert result["completed_at"] is not None

    # Verify contract and extraction references.
    assert result["result"]["contract_id"] == "contract-001"
    assert result["result"]["extraction_id"] == "extraction-001"

    # Verify processing metadata.
    assert result["result"]["processing_metadata"]["total_batches"] == 1

    # Verify Risk Register generation.
    risk_register = result["result"]["risk_register"]

    assert risk_register["total_risks"] == 0
    assert risk_register["total_evidence_items"] == 0
    assert risk_register["verified_evidence_items"] == 0
    assert risk_register["unverified_evidence_items"] == 0
    assert risk_register["is_consistent"] is True
    assert risk_register["entries"] == []
    assert risk_register["issues"] == []

    # Verify Conflict Intelligence generation.
    conflict_report = result["result"]["conflict_report"]

    assert conflict_report["total_conflicts"] == 0
    assert conflict_report["total_claims"] == 0
    assert conflict_report["verified_claims"] == 0
    assert conflict_report["unverified_claims"] == 0
    assert conflict_report["unresolved_conflicts"] == 0
    assert conflict_report["total_issues"] == 0
    assert conflict_report["error_count"] == 0
    assert conflict_report["warning_count"] == 0
    assert conflict_report["is_consistent"] is True
    assert conflict_report["entries"] == []
    assert conflict_report["issues"] == []

    # Verify Risk Register persistence.
    persisted_analysis = await db.analyses.find_one({
        "analysis_id": "analysis-001",
        "user_id": "user-001",
    })

    assert persisted_analysis is not None
    assert persisted_analysis["status"] == "completed"
    assert "risk_register" in persisted_analysis["result"]

    assert (
        persisted_analysis["result"]["risk_register"]
        == risk_register
    )

    # Verify Conflict Intelligence persistence.
    assert "conflict_report" in persisted_analysis["result"]

    assert (
        persisted_analysis["result"]["conflict_report"]
        == conflict_report
    )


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


@pytest.mark.anyio
async def test_cross_batch_conflicts_are_merged_before_evidence_validation(
    monkeypatch,
):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    cross_batch_conflicts = [
        {
            "field_name": "initial_term",
            "description": "The contract specifies inconsistent initial terms.",
            "conflicting_values": [
                {
                    "field_name": "initial_term",
                    "value": "12 months",
                    "explanation": "The initial term is twelve months.",
                    "source_quote": "The initial term shall be 12 months.",
                    "source_location": "Clause 2.1",
                },
                {
                    "field_name": "initial_term",
                    "value": "24 months",
                    "explanation": "The initial term is twenty-four months.",
                    "source_quote": "The initial term shall be 24 months.",
                    "source_location": "Clause 18.1",
                },
            ],
            "resolution_status": "requires_human_review",
        }
    ]

    monkeypatch.setattr(
        orchestration,
        "get_database",
        lambda: db,
    )

    configure_successful_pipeline(
        monkeypatch,
        cross_batch_conflicts=cross_batch_conflicts,
    )

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "completed"

    # The detector received the batch results.
    orchestration.detect_cross_batch_conflicts.assert_awaited_once()

    # Evidence validation received the merged conflicts,
    # not only the (empty) synthesized conflicts.
    evidence_call = orchestration.validate_contract_evidence.await_args
    validated_understanding = evidence_call.kwargs["understanding"]

    assert validated_understanding["conflicts"] == cross_batch_conflicts

    # The merged conflict is saved and reported.
    assert (
        result["result"]["understanding"]["conflicts"]
        == cross_batch_conflicts
    )
    assert result["result"]["conflict_report"]["total_conflicts"] == 1
    assert result["result"]["conflict_report"]["total_claims"] == 2

    # Eight-stage progress is reported on completion.
    assert result["progress"]["completed_stages"] == 8
    assert result["progress"]["total_stages"] == 8

@pytest.mark.anyio
async def test_run_contract_analysis_extracts_obligations_automatically(
    monkeypatch,
):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(
        orchestration,
        "get_database",
        lambda: db,
    )

    configure_successful_pipeline(monkeypatch)

    obligations_mock = AsyncMock(
        return_value={
            "contract_id": "contract-001",
            "analysis_id": "analysis-001",
            "extraction_id": "extraction-001",
            "total_batches": 2,
            "total_extracted": 5,
            "total_obligations": 4,
            "obligations": [],
        }
    )

    monkeypatch.setattr(
        orchestration,
        "extract_and_store_contract_obligations",
        obligations_mock,
    )

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "completed"

    obligations_mock.assert_awaited_once_with(
        contract_id="contract-001",
        analysis_id="analysis-001",
        user_id="user-001",
        expected_extraction_id="extraction-001",
    )

    assert result["result"]["obligations_summary"] == {
        "total_obligations": 4,
        "total_batches": 2,
    }

    assert result["progress"]["completed_stages"] == 8
    assert result["progress"]["total_stages"] == 8
    assert result["progress"]["percentage"] == 100


@pytest.mark.anyio
async def test_run_contract_analysis_fails_when_obligations_extraction_fails(
    monkeypatch,
):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(
        orchestration,
        "get_database",
        lambda: db,
    )

    configure_successful_pipeline(monkeypatch)

    obligations_mock = AsyncMock(
        side_effect=RuntimeError(
            "Simulated obligations extraction failure"
        )
    )

    monkeypatch.setattr(
        orchestration,
        "extract_and_store_contract_obligations",
        obligations_mock,
    )

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "failed"
    assert "obligations extraction" in result["error"].lower()

    assert result["progress"]["current_stage"] == "failed"
    assert result["progress"]["failed_stage"] == (
        "obligations_extraction"
    )

    assert result["completed_at"] is None

    obligations_mock.assert_awaited_once()


@pytest.mark.anyio
async def test_run_contract_analysis_saves_lifecycle_summary(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)
    configure_successful_pipeline(monkeypatch)

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "completed"
    assert result["result"]["lifecycle_summary"] == {
        "total_records": 3,
        "total_batches": 1,
    }

    orchestration.extract_and_store_contract_lifecycle.assert_awaited_once_with(
        contract_id="contract-001",
        analysis_id="analysis-001",
        user_id="user-001",
        expected_extraction_id="extraction-001",
    )

    # The API schema forbids unknown keys, so it must accept the summary.
    field = AnalysisResult.model_fields["lifecycle_summary"]
    TypeAdapter(field.annotation).validate_python(
        result["result"]["lifecycle_summary"]
    )


@pytest.mark.anyio
async def test_failed_lifecycle_batch_marks_the_analysis_failed(monkeypatch):
    analysis, contract = make_documents()
    db = FakeDatabase(analysis, contract)

    monkeypatch.setattr(orchestration, "get_database", lambda: db)
    configure_successful_pipeline(monkeypatch)

    # The real batch error, so its shape matches what is logged.
    async def fail(**kwargs):
        monkeypatch.setattr(
            lifecycle_service,
            "analyze_lifecycle_batch",
            AsyncMock(side_effect=RuntimeError("Simulated failure")),
        )
        await lifecycle_service.extract_lifecycle_batches(
            {"batches": [{"batch_index": 0}]}
        )

    monkeypatch.setattr(
        orchestration, "extract_and_store_contract_lifecycle", fail
    )

    result = await orchestration.run_contract_analysis(
        analysis_id="analysis-001",
        user_id="user-001",
    )

    assert result["status"] == "failed"
    assert result["progress"]["failed_stage"] == "lifecycle_extraction"
    assert "lifecycle extraction" in result["error"]
