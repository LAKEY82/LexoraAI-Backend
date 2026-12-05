
from app.schemas.analysis_results import (
    BatchEvidenceFinding,
    ContractConflict
)


def test_contract_conflict_schema():

    finding_1 = BatchEvidenceFinding(
        field_name="expiry_date",
        value="2027-01-01",
        explanation="Expiry date identified in the first section.",
        source_quote="This agreement expires on January 1, 2027.",
        source_location="page_2"
    )

    finding_2 = BatchEvidenceFinding(
        field_name="expiry_date",
        value="2028-01-01",
        explanation="A different expiry date appears in another section.",
        source_quote="The agreement shall terminate on January 1, 2028.",
        source_location="page_8"
    )

    conflict = ContractConflict(
        field_name="expiry_date",
        description="Two different expiry dates were identified.",
        conflicting_values=[finding_1, finding_2]
    )

    assert conflict.field_name == "expiry_date"

    assert len(conflict.conflicting_values) == 2

    assert (
        conflict.resolution_status
        == "requires_human_review"
    )

    assert (
        conflict.conflicting_values[0].source_location
        == "page_2"
    )
