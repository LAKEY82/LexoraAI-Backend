
import pytest
from pydantic import ValidationError

from app.schemas.analysis_results import (
    UnderstandingBatchResult,
)


def test_batch_result_defaults_to_empty_conflicts():
    result = UnderstandingBatchResult(
        summary="Payment provisions identified."
    )

    assert result.conflicts == []


def test_batch_result_accepts_conflicting_claims():
    result = UnderstandingBatchResult(
        summary="Two payment deadlines were identified.",
        conflicts=[
            {
                "field_name": "Payment deadline",
                "description": (
                    "The agreement contains two different "
                    "payment deadlines for the same obligation."
                ),
                "resolution_status": "requires_human_review",
                "conflicting_values": [
                    {
                        "field_name": "Payment deadline",
                        "value": "15 days",
                        "explanation": (
                            "The first provision specifies "
                            "payment within 15 days."
                        ),
                        "source_quote": (
                            "Payment shall be made within "
                            "15 days of invoice receipt."
                        ),
                        "source_location": "Page 4, Section 3.1",
                    },
                    {
                        "field_name": "Payment deadline",
                        "value": "30 days",
                        "explanation": (
                            "The second provision specifies "
                            "payment within 30 days."
                        ),
                        "source_quote": (
                            "All invoices shall be paid "
                            "within 30 days."
                        ),
                        "source_location": "Page 8, Section 7.2",
                    },
                ],
            }
        ],
    )

    assert len(result.conflicts) == 1

    conflict = result.conflicts[0]

    assert conflict.field_name == "Payment deadline"
    assert len(conflict.conflicting_values) == 2

    assert conflict.conflicting_values[0].value == "15 days"
    assert conflict.conflicting_values[1].value == "30 days"

    assert (
        conflict.conflicting_values[0].source_location
        == "Page 4, Section 3.1"
    )


def test_batch_conflict_rejects_missing_source_evidence():
    with pytest.raises(ValidationError):
        UnderstandingBatchResult(
            summary="Potential payment conflict.",
            conflicts=[
                {
                    "field_name": "Payment deadline",
                    "description": "Different payment deadlines.",
                    "conflicting_values": [
                        {
                            "field_name": "Payment deadline",
                            "value": "15 days",
                            "explanation": "First deadline.",
                        }
                    ],
                }
            ],
        )
