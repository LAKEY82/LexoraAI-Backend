
import pytest
from pydantic import ValidationError

from app.schemas.analysis_results import (
    AnalysisResult,
    EvidenceValidationReport,
    RiskSummary,
)


def build_valid_analysis_result():
    return {
        "contract_id": "contract-123",
        "extraction_id": "extraction-123",
        "analysis_type": "full",
        "understanding": {
            "contract_title": "Software Services Agreement",
            "contract_type": "Service Agreement",
            "contract_purpose": "Provide software development services.",
            "summary": "An agreement for software development.",
            "parties": [
                {
                    "name": "ABC Ltd",
                    "role": "Client",
                    "description": "The client receiving services."
                }
            ],
            "represented_party": "ABC Ltd",
            "represented_party_role": "Client",
            "effective_date": None,
            "expiry_date": None,
            "governing_law": None,
            "jurisdiction": None,
            "important_terms": [],
            "main_responsibilities": [],
            "observations": [],
            "risks": [],
            "missing_information": [],
            "overall_explanation": "No significant findings."
        },
        "evidence_validation": {
            "contract_id": "contract-123",
            "extraction_id": "extraction-123",
            "total_evidence": 1,
            "verified_evidence": 1,
            "unverified_evidence": 0,
            "verification_rate": 100.0,
            "status_counts": {
                "verified": 1,
                "normalized_match": 0,
                "not_found": 0,
                "invalid_location": 0,
                "ambiguous": 0
            },
            "evidence": [
                {
                    "path": "risks.0",
                    "source_quote": "Payment is due within 30 days.",
                    "claimed_source_location": "page_1",
                    "status": "verified",
                    "matched_chunk_indexes": [0],
                    "matched_source_locations": ["page_1"],
                    "matched_page_numbers": [1],
                    "message": "The exact evidence quote was found."
                }
            ]
        },
        "risk_summary": {
            "overall_risk_level": "not_assessed",
            "highest_risk_score": None,
            "total_risks": 0
        },
        "processing_metadata": {
            "total_batches": 1,
            "successful_batches": 1,
            "total_source_chunks": 2,
            "total_source_blocks": 2
        }
    }


def test_valid_analysis_result_is_accepted():
    result = AnalysisResult.model_validate(
        build_valid_analysis_result()
    )

    assert result.contract_id == "contract-123"
    assert result.analysis_type == "full"
    assert result.evidence_validation.verified_evidence == 1


def test_invalid_risk_score_is_rejected():
    data = build_valid_analysis_result()

    data["risk_summary"]["highest_risk_score"] = 30

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_invalid_verification_status_is_rejected():
    data = build_valid_analysis_result()

    data["evidence_validation"]["evidence"][0]["status"] = (
        "probably_verified"
    )

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_unexpected_result_field_is_rejected():
    data = build_valid_analysis_result()

    data["unexpected_field"] = "not allowed"

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_invalid_processing_metadata_is_rejected():
    data = build_valid_analysis_result()

    data["processing_metadata"]["total_batches"] = -1

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_invalid_verification_rate_is_rejected():
    data = build_valid_analysis_result()

    data["evidence_validation"]["verification_rate"] = 150

    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_empty_risk_summary_is_valid():
    result = RiskSummary.model_validate({
        "overall_risk_level": "not_assessed",
        "highest_risk_score": None,
        "total_risks": 0
    })

    assert result.total_risks == 0


def test_invalid_evidence_counts_are_rejected():
    with pytest.raises(ValidationError):
        EvidenceValidationReport.model_validate({
            "contract_id": "contract-123",
            "extraction_id": "extraction-123",
            "total_evidence": 1,
            "verified_evidence": 2,
            "unverified_evidence": -1,
            "verification_rate": 100,
            "status_counts": {
                "verified": 1,
                "normalized_match": 0,
                "not_found": 0,
                "invalid_location": 0,
                "ambiguous": 0
            },
            "evidence": []
        })
