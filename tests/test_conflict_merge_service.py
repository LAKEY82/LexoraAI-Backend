
from app.services.conflict_merge_service import merge_contract_conflicts


def make_claim(value, quote, location):
    return {
        "field_name": "initial_term",
        "value": value,
        "explanation": "The contract states this value.",
        "source_quote": quote,
        "source_location": location,
    }


def make_conflict(claims, status="requires_human_review"):
    return {
        "field_name": "initial_term",
        "description": "The agreement contains inconsistent initial terms.",
        "conflicting_values": claims,
        "resolution_status": status,
    }


def test_merge_preserves_conflicts_from_both_sources():
    shared_claim = make_claim(
        "12 months",
        "Initial term is 12 months.",
        "Clause 2.1",
    )

    synthesized = [
        make_conflict([
            shared_claim,
            make_claim(
                "24 months",
                "Initial term is 24 months.",
                "Clause 18.1",
            ),
        ])
    ]

    cross_batch = [
        make_conflict([
            shared_claim,
            make_claim(
                "24 months",
                "The initial term shall be 24 months.",
                "Clause 18.1",
            ),
        ])
    ]

    result = merge_contract_conflicts(synthesized, cross_batch)

    assert len(result) == 1
    assert len(result[0]["conflicting_values"]) == 3


def test_merge_deduplicates_identical_claims():
    claim = make_claim(
        "12 months",
        "Initial term is 12 months.",
        "Clause 2.1",
    )

    result = merge_contract_conflicts(
        [make_conflict([claim])],
        [make_conflict([claim])],
    )

    assert len(result) == 1
    assert len(result[0]["conflicting_values"]) == 1


def test_merge_keeps_different_conflicts_separate():
    first = make_conflict([
        make_claim("12 months", "Initial term is 12 months.", "Clause 2.1"),
        make_claim("24 months", "Initial term is 24 months.", "Clause 18.1"),
    ])

    second = {
        **make_conflict([
            make_claim("30 days", "Notice is 30 days.", "Clause 14.4"),
            make_claim("90 days", "Notice is 90 days.", "Clause 18.2"),
        ]),
        "field_name": "renewal_notice",
    }

    result = merge_contract_conflicts([first], [second])

    assert len(result) == 2


def test_merge_requires_human_review_when_statuses_disagree():
    synthesized = [
        make_conflict(
            [
                make_claim("12 months", "Term is 12 months.", "Clause 2.1"),
                make_claim("24 months", "Term is 24 months.", "Clause 18.1"),
            ],
            status="resolved",
        )
    ]

    cross_batch = [
        make_conflict(
            [
                make_claim("12 months", "Term is 12 months.", "Clause 2.1"),
                make_claim("24 months", "Term is 24 months.", "Clause 18.1"),
            ],
            status="unresolved",
        )
    ]

    result = merge_contract_conflicts(synthesized, cross_batch)

    assert result[0]["resolution_status"] == "requires_human_review"


def test_merge_does_not_mutate_input_records():
    synthesized = [
        make_conflict([
            make_claim("12 months", "Term is 12 months.", "Clause 2.1")
        ])
    ]
    cross_batch = [
        make_conflict([
            make_claim("24 months", "Term is 24 months.", "Clause 18.1")
        ])
    ]

    original_synthesized = [
        make_conflict([
            make_claim("12 months", "Term is 12 months.", "Clause 2.1")
        ])
    ]

    merge_contract_conflicts(synthesized, cross_batch)

    assert synthesized == original_synthesized
    assert len(synthesized[0]["conflicting_values"]) == 1


def test_merge_handles_empty_inputs():
    assert merge_contract_conflicts([], []) == []
    assert merge_contract_conflicts(None, None) == []

def test_same_field_and_values_without_shared_evidence_remain_separate():
    synthesized = [
        make_conflict([
            make_claim(
                "12 months",
                "The first term is 12 months.",
                "Clause 2.1",
            ),
            make_claim(
                "24 months",
                "The first term is 24 months.",
                "Clause 18.1",
            ),
        ])
    ]

    cross_batch = [
        make_conflict([
            make_claim(
                "12 months",
                "The renewal period is 12 months.",
                "Clause 7.1",
            ),
            make_claim(
                "24 months",
                "The renewal period is 24 months.",
                "Clause 19.1",
            ),
        ])
    ]

    result = merge_contract_conflicts(synthesized, cross_batch)

    assert len(result) == 2