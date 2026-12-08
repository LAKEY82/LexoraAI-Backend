
from types import SimpleNamespace

import pytest

from app.services.risk_coverage_service import (
    validate_clause_risk_coverage,
)


def make_assessment(
    item_type="important_term",
    item_index=0,
    status="reviewed_no_material_risk",
    related_risk_indices=None,
):
    return SimpleNamespace(
        item_type=item_type,
        item_index=item_index,
        status=status,
        explanation="Assessment explanation.",
        related_risk_indices=(
            related_risk_indices
            if related_risk_indices is not None
            else []
        ),
    )


def make_understanding(
    important_terms=None,
    observations=None,
    risks=None,
    assessments=None,
):
    return SimpleNamespace(
        important_terms=(
            important_terms if important_terms is not None else []
        ),
        observations=(
            observations if observations is not None else []
        ),
        risks=risks if risks is not None else [],
        clause_risk_assessments=(
            assessments if assessments is not None else []
        ),
    )


def test_empty_contract_has_complete_coverage():

    understanding = make_understanding()

    report = validate_clause_risk_coverage(understanding)

    assert report.total_findings == 0
    assert report.valid_assessments == 0
    assert report.coverage_percentage == 100.0
    assert report.is_complete is True


def test_all_findings_have_valid_assessments():

    understanding = make_understanding(
        important_terms=["Term 1", "Term 2"],
        observations=["Observation 1"],
        assessments=[
            make_assessment(
                item_type="important_term",
                item_index=0,
            ),
            make_assessment(
                item_type="important_term",
                item_index=1,
            ),
            make_assessment(
                item_type="observation",
                item_index=0,
                status="requires_review",
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.total_findings == 3
    assert report.total_assessments == 3
    assert report.valid_assessments == 3
    assert report.coverage_percentage == 100.0
    assert report.unresolved_review_count == 1
    assert report.is_complete is True


def test_missing_assessment_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1", "Term 2"],
        assessments=[
            make_assessment(item_index=0),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.missing_assessments == 1
    assert report.valid_assessments == 1
    assert report.coverage_percentage == 50.0
    assert report.is_complete is False


def test_duplicate_assessments_are_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        assessments=[
            make_assessment(item_index=0),
            make_assessment(item_index=0),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.duplicate_assessments == 1
    assert report.valid_assessments == 0
    assert report.coverage_percentage == 0.0
    assert report.is_complete is False


def test_invalid_item_reference_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        assessments=[
            make_assessment(item_index=5),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.invalid_item_references == 1
    assert report.missing_assessments == 1
    assert report.is_complete is False


def test_invalid_risk_reference_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        risks=["Risk 1"],
        assessments=[
            make_assessment(
                status="risk_identified",
                related_risk_indices=[5],
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.invalid_risk_references == 1
    assert report.valid_assessments == 0
    assert report.is_complete is False


def test_risk_identified_without_related_risk_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        assessments=[
            make_assessment(
                status="risk_identified",
                related_risk_indices=[],
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.risk_identified_without_risk == 1
    assert report.valid_assessments == 0
    assert report.is_complete is False


def test_risk_without_clause_assessment_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        risks=["Risk 1"],
        assessments=[
            make_assessment(
                status="reviewed_no_material_risk",
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.risks_without_clause_assessment == [0]
    assert report.valid_assessments == 1
    assert report.is_complete is False


def test_valid_risk_assessment_links_risk():

    understanding = make_understanding(
        important_terms=["Term 1"],
        risks=["Risk 1"],
        assessments=[
            make_assessment(
                status="risk_identified",
                related_risk_indices=[0],
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.valid_assessments == 1
    assert report.invalid_risk_references == 0
    assert report.risks_without_clause_assessment == []
    assert report.coverage_percentage == 100.0
    assert report.is_complete is True


def test_duplicate_risk_reference_is_detected():

    understanding = make_understanding(
        important_terms=["Term 1"],
        risks=["Risk 1"],
        assessments=[
            make_assessment(
                status="risk_identified",
                related_risk_indices=[0, 0],
            ),
        ],
    )

    report = validate_clause_risk_coverage(understanding)

    assert report.invalid_risk_references == 1
    assert report.valid_assessments == 0
    assert report.is_complete is False
