
from app.schemas.analysis_results import (
    UnderstandingBatchResult,
    BatchEvidenceFinding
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
