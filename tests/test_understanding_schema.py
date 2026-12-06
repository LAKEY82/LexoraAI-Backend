
from app.schemas.analysis_results import (
    UnderstandingBatchResult,
    BatchEvidenceFinding,
    ContractRisk
)


def test_understanding_batch_result():
    result = UnderstandingBatchResult(
        summary="This section describes payment terms.",
        identified_facts=[
            BatchEvidenceFinding(
                field_name="payment_period",
                value="30 days",
                explanation="Payment is due within 30 days.",
                source_quote="Payment shall be made within thirty days.",
                source_location="page_3"
            )
        ]
    )

    assert result.summary
    assert len(result.identified_facts) == 1

    assert (
        result.identified_facts[0].source_location
        == "page_3"
    )


def test_understanding_batch_empty_findings():
    result = UnderstandingBatchResult(
        summary="This section contains general introductory information."
    )

    assert result.identified_facts == []
    assert result.important_terms == []
    assert result.observations == []
    assert result.main_responsibilities == []

def test_contract_risk_supports_evidence_verification():
    risk = ContractRisk.model_validate({
        "title": "Late payment penalty",
        "category": "financial",
        "description": "The contract imposes a late payment penalty.",
        "why_it_is_a_risk": "The company may face additional costs.",
        "potential_consequences": [
            "Unexpected financial expenses"
        ],
        "affected_party": "ABC Company",
        "likelihood": 4,
        "impact": 5,
        "source_quote": (
            "The tenant shall pay a penalty "
            "of LKR 10,000 for late payment."
        ),
        "source_location": "page_2",
        "evidence_verification": {
            "status": "verified",
            "matched_chunk_indexes": [1],
            "matched_source_locations": ["page_2"],
            "matched_page_numbers": [2],
            "message": "The exact quote was found."
        },
        "additional_evidence": [
            {
                "source_quote": (
                    "Payment must be made "
                    "on or before the fifth day."
                ),
                "source_location": "page_2",
                "evidence_verification": {
                    "status": "normalized_match",
                    "matched_chunk_indexes": [1],
                    "matched_source_locations": ["page_2"],
                    "matched_page_numbers": [2],
                    "message": "The normalized quote was found."
                }
            }
        ]
    })

    assert risk.evidence_verification.status == "verified"

    assert (
        risk.additional_evidence[0]
        .evidence_verification.status
        == "normalized_match"
    )

    assert risk.risk_score is None
    assert risk.risk_level is None