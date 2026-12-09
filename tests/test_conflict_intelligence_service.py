
import pytest

from app.services.conflict_intelligence_service import (
    build_conflict_report,
)


def make_claim(
    value,
    quote,
    location,
):
    return {
        "field_name": "contract_duration",
        "value": value,
        "explanation": f"The contract states {value}.",
        "source_quote": quote,
        "source_location": location,
    }


def make_verification(
    path,
    status="verified",
):
    return {
        "path": path,
        "source_quote": "Original contract quotation",
        "claimed_source_location": "page_1",
        "status": status,
        "matched_chunk_indexes": [0] if status in {
            "verified",
            "normalized_match",
        } else [],
        "matched_source_locations": ["page_1"] if status in {
            "verified",
            "normalized_match",
        } else [],
        "matched_page_numbers": [1] if status in {
            "verified",
            "normalized_match",
        } else [],
        "message": "Evidence verification result.",
    }


def make_understanding():
    return {
        "conflicts": [
            {
                "field_name": "contract_duration",
                "description": (
                    "Different contract durations appear "
                    "in separate provisions."
                ),
                "resolution_status": "requires_human_review",
                "conflicting_values": [
                    make_claim(
                        "12 months",
                        "The agreement shall remain valid for twelve months.",
                        "page_1",
                    ),
                    make_claim(
                        "24 months",
                        "The agreement shall remain valid for twenty-four months.",
                        "page_5",
                    ),
                ],
            }
        ]
    }


def make_validation():
    return {
        "evidence": [
            make_verification(
                "conflicts.0.conflicting_values.0",
                "verified",
            ),
            make_verification(
                "conflicts.0.conflicting_values.1",
                "normalized_match",
            ),
        ]
    }


def test_build_conflict_report_with_verified_claims():

    report = build_conflict_report(
        understanding=make_understanding(),
        evidence_validation=make_validation(),
    )

    assert report.total_conflicts == 1
    assert report.total_claims == 2
    assert report.verified_claims == 2
    assert report.unverified_claims == 0

    assert report.unresolved_conflicts == 1

    assert report.is_consistent is True
    assert report.error_count == 0
    assert report.warning_count == 0

    entry = report.entries[0]

    assert entry.field_name == "contract_duration"

    assert (
        entry.resolution_status
        == "requires_human_review"
    )

    assert (
        entry.conflicting_values[0]
        .evidence_verification.status
        == "verified"
    )

    assert (
        entry.conflicting_values[1]
        .evidence_verification.status
        == "normalized_match"
    )


def test_unverified_claim_creates_warning():

    validation = make_validation()

    validation["evidence"][1]["status"] = "not_found"

    report = build_conflict_report(
        understanding=make_understanding(),
        evidence_validation=validation,
    )

    assert report.verified_claims == 1
    assert report.unverified_claims == 1

    assert report.warning_count == 1
    assert report.error_count == 0

    assert report.is_consistent is True

    assert (
        report.entries[0]
        .conflicting_values[1]
        .evidence_verification.status
        == "not_found"
    )


def test_missing_claim_verification_creates_warning():

    report = build_conflict_report(
        understanding=make_understanding(),
        evidence_validation={"evidence": []},
    )

    assert report.total_claims == 2
    assert report.verified_claims == 0
    assert report.unverified_claims == 2

    assert report.warning_count == 2

    assert all(
        claim.evidence_verification is None
        for claim in report.entries[0].conflicting_values
    )


def test_conflict_with_one_claim_is_structurally_invalid():

    understanding = make_understanding()

    understanding["conflicts"][0]["conflicting_values"] = [
        make_claim(
            "12 months",
            "The agreement shall remain valid for twelve months.",
            "page_1",
        )
    ]

    validation = {
        "evidence": [
            make_verification(
                "conflicts.0.conflicting_values.0"
            )
        ]
    }

    report = build_conflict_report(
        understanding=understanding,
        evidence_validation=validation,
    )

    assert report.total_conflicts == 1
    assert report.total_claims == 1

    assert report.error_count == 2
    assert report.is_consistent is False

    issue_codes = {
        issue.code
        for issue in report.issues
    }

    assert "INSUFFICIENT_CONFLICT_CLAIMS" in issue_codes
    assert "INSUFFICIENT_DISTINCT_VALUES" in issue_codes


def test_duplicate_claim_creates_warning():

    understanding = make_understanding()

    duplicate = dict(
        understanding["conflicts"][0]["conflicting_values"][0]
    )

    understanding["conflicts"][0]["conflicting_values"].append(
        duplicate
    )

    validation = {
        "evidence": [
            make_verification(
                "conflicts.0.conflicting_values.0"
            ),
            make_verification(
                "conflicts.0.conflicting_values.1"
            ),
            make_verification(
                "conflicts.0.conflicting_values.2"
            ),
        ]
    }

    report = build_conflict_report(
        understanding=understanding,
        evidence_validation=validation,
    )

    assert report.total_claims == 3

    assert report.warning_count == 1

    assert any(
        issue.code == "DUPLICATE_CONFLICT_CLAIM"
        for issue in report.issues
    )


def test_empty_conflict_list_produces_empty_report():

    report = build_conflict_report(
        understanding={"conflicts": []},
        evidence_validation={"evidence": []},
    )

    assert report.total_conflicts == 0
    assert report.total_claims == 0
    assert report.verified_claims == 0
    assert report.unverified_claims == 0
    assert report.unresolved_conflicts == 0

    assert report.total_issues == 0
    assert report.error_count == 0
    assert report.warning_count == 0

    assert report.is_consistent is True

    assert report.entries == []
    assert report.issues == []


def test_resolved_conflict_is_not_counted_as_unresolved():

    understanding = make_understanding()

    understanding["conflicts"][0]["resolution_status"] = "resolved"

    report = build_conflict_report(
        understanding=understanding,
        evidence_validation=make_validation(),
    )

    assert report.unresolved_conflicts == 0

    assert (
        report.entries[0].resolution_status
        == "resolved"
    )


def test_duplicate_conflict_record_creates_warning():

    understanding = make_understanding()

    original_conflict = understanding["conflicts"][0]

    duplicate_conflict = dict(original_conflict)

    # Reverse the claims to verify that duplicate detection
    # does not depend on claim ordering.
    duplicate_conflict["conflicting_values"] = list(
        reversed(original_conflict["conflicting_values"])
    )

    understanding["conflicts"].append(duplicate_conflict)

    validation = {
        "evidence": [
            make_verification(
                f"conflicts.{conflict_index}."
                f"conflicting_values.{claim_index}"
            )
            for conflict_index in range(2)
            for claim_index in range(2)
        ]
    }

    report = build_conflict_report(
        understanding=understanding,
        evidence_validation=validation,
    )

    # Both original records remain in the report.
    assert report.total_conflicts == 2
    assert report.total_claims == 4

    assert report.warning_count == 1

    duplicate_issues = [
        issue
        for issue in report.issues
        if issue.code == "DUPLICATE_CONFLICT_RECORD"
    ]

    assert len(duplicate_issues) == 1
    assert duplicate_issues[0].conflict_index == 1


def test_resolved_conflict_with_unverified_evidence_creates_warning():

    understanding = make_understanding()

    understanding["conflicts"][0]["resolution_status"] = "resolved"

    validation = make_validation()

    validation["evidence"][1]["status"] = "not_found"

    report = build_conflict_report(
        understanding=understanding,
        evidence_validation=validation,
    )

    assert report.unresolved_conflicts == 0

    assert report.verified_claims == 1
    assert report.unverified_claims == 1

    issue_codes = {
        issue.code
        for issue in report.issues
    }

    assert "UNVERIFIED_CLAIM_EVIDENCE" in issue_codes

    assert (
        "RESOLVED_CONFLICT_WITH_UNVERIFIED_EVIDENCE"
        in issue_codes
    )

    assert report.warning_count == 2
    assert report.error_count == 0
