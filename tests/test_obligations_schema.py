
from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.obligations import (
    ContractObligation,
    ObligationExtractionItem,
    ObligationExtractionResult,
    ObligationsResponse,
)


def make_obligation(**overrides):
    data = {
        "title": "Pay monthly service fees",
        "description": "The Customer must pay undisputed monthly service fees.",
        "responsible_party": "ABC TECHNOLOGIES (PVT) LTD.",
        "obligation_type": "payment",
        "trigger_event": "Receipt of a valid invoice",
        "deadline_type": "relative",
        "deadline_expression": "Within 30 calendar days of receipt",
        "deadline_date": None,
        "frequency": "recurring",
        "frequency_details": "Monthly",
        "source_quote": (
            "The Customer shall pay all undisputed invoices "
            "within thirty (30) calendar days of receipt."
        ),
        "source_location": "Clause 4.2, Page 5",
    }

    data.update(overrides)
    return data


def test_valid_relative_deadline_obligation():
    obligation = ObligationExtractionItem(
        **make_obligation()
    )

    assert obligation.deadline_type == "relative"
    assert obligation.deadline_expression == (
        "Within 30 calendar days of receipt"
    )
    assert obligation.deadline_date is None


def test_valid_fixed_date_obligation():
    obligation = ObligationExtractionItem(
        **make_obligation(
            deadline_type="fixed_date",
            deadline_expression="On or before 1 January 2027",
            deadline_date=date(2027, 1, 1),
            trigger_event=None,
            frequency="one_time",
            frequency_details=None,
        )
    )

    assert obligation.deadline_type == "fixed_date"
    assert obligation.deadline_date == date(2027, 1, 1)


def test_obligation_without_specified_deadline():
    obligation = ObligationExtractionItem(
        **make_obligation(
            deadline_type="not_specified",
            deadline_expression=None,
            deadline_date=None,
            trigger_event=None,
        )
    )

    assert obligation.deadline_type == "not_specified"
    assert obligation.deadline_expression is None
    assert obligation.deadline_date is None


def test_extraction_result_accepts_multiple_obligations():
    result = ObligationExtractionResult(
        obligations=[
            make_obligation(),
            make_obligation(
                title="Maintain service availability",
                description="The Provider must maintain the agreed service availability.",
                responsible_party="NEXORA DIGITAL SOLUTIONS (PVT) LTD.",
                obligation_type="service_delivery",
                deadline_type="not_specified",
                deadline_expression=None,
                deadline_date=None,
                frequency="ongoing",
                frequency_details="Throughout the Agreement",
                source_quote=(
                    "The Provider shall maintain the agreed "
                    "service availability throughout the Agreement."
                ),
                source_location="Clause 3.2, Page 5",
            ),
        ]
    )

    assert len(result.obligations) == 2


def test_obligation_rejects_invalid_obligation_type():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(
                obligation_type="invalid_type"
            )
        )


def test_obligation_rejects_invalid_deadline_type():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(
                deadline_type="calculated"
            )
        )


def test_obligation_rejects_missing_source_quote():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(source_quote="")
        )


def test_obligation_rejects_unexpected_fields():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(
                invented_calendar_deadline=True
            )
        )


def test_contract_obligation_accepts_backend_metadata():
    now = datetime.now(timezone.utc)

    data = make_obligation()
    data.update({
        "obligation_id": "obligation-001",
        "contract_id": "contract-001",
        "analysis_id": "analysis-001",
        "extraction_id": "extraction-001",
        "user_id": "user-001",
        "status": "pending",
        "verification": {
            "status": "verified",
            "matched_chunk_indexes": [2],
            "matched_source_locations": ["Clause 4.2, Page 5"],
            "matched_page_numbers": [5],
            "message": "Source quote verified.",
        },
        "created_at": now,
        "updated_at": now,
    })

    obligation = ContractObligation(**data)

    assert obligation.obligation_id == "obligation-001"
    assert obligation.status == "pending"
    assert obligation.verification.status == "verified"


def test_contract_obligation_rejects_invalid_lifecycle_status():
    now = datetime.now(timezone.utc)

    data = make_obligation()
    data.update({
        "obligation_id": "obligation-001",
        "contract_id": "contract-001",
        "analysis_id": "analysis-001",
        "extraction_id": "extraction-001",
        "user_id": "user-001",
        "status": "in_progress",
        "verification": {
            "status": "verified",
        },
        "created_at": now,
        "updated_at": now,
    })

    with pytest.raises(ValidationError):
        ContractObligation(**data)


def test_obligations_response_accepts_empty_result():
    response = ObligationsResponse(
        contract_id="contract-001",
        analysis_id="analysis-001",
        total_obligations=0,
        obligations=[],
    )

    assert response.total_obligations == 0
    assert response.obligations == []


def test_obligations_response_rejects_negative_total():
    with pytest.raises(ValidationError):
        ObligationsResponse(
            contract_id="contract-001",
            analysis_id="analysis-001",
            total_obligations=-1,
            obligations=[],
        )


# ---------- Dateless "fixed" deadlines are repaired, not rejected ----------

def test_recurring_deadline_marked_fixed_becomes_relative():
    """Analysis bd961890 failed on this: a monthly report labelled
    fixed_date with no date failed the whole batch three times."""

    obligation = ObligationExtractionItem(
        **make_obligation(
            title="Issue Monthly Service Report",
            deadline_type="fixed_date",
            deadline_expression="By the 5th Business Day of each month",
            deadline_date=None,
        )
    )

    assert obligation.deadline_type == "relative"
    assert obligation.deadline_date is None
    assert obligation.deadline_expression == (
        "By the 5th Business Day of each month"
    )


def test_fixed_deadline_without_date_or_wording_is_not_specified():
    obligation = ObligationExtractionItem(
        **make_obligation(
            deadline_type="fixed_date",
            deadline_expression=None,
        )
    )

    assert obligation.deadline_type == "not_specified"
    assert obligation.deadline_date is None


def test_one_dateless_fixed_deadline_does_not_fail_the_batch():
    result = ObligationExtractionResult(
        obligations=[
            make_obligation(),
            make_obligation(
                deadline_type="fixed_date",
                deadline_expression="Monthly",
                deadline_date=None,
            ),
        ]
    )

    assert [o.deadline_type for o in result.obligations] == [
        "relative", "relative",
    ]


@pytest.mark.parametrize("written", [
    "1 January 2027", "1st January 2027", "January 1, 2027", "1 Jan 2027",
])
def test_written_deadline_dates_are_accepted(written):
    obligation = ObligationExtractionItem(
        **make_obligation(
            deadline_type="fixed_date",
            deadline_expression="On or before " + written,
            deadline_date=written,
        )
    )

    assert obligation.deadline_type == "fixed_date"
    assert obligation.deadline_date == date(2027, 1, 1)


def test_ambiguous_numeric_deadline_date_is_still_rejected():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(
                deadline_type="fixed_date",
                deadline_date="01/02/2027",
            )
        )


def test_relative_deadline_with_a_calculated_date_is_still_rejected():
    with pytest.raises(ValidationError):
        ObligationExtractionItem(
            **make_obligation(deadline_date=date(2027, 2, 1))
        )
