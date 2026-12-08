
import pytest

from pydantic import ValidationError

from app.schemas.analysis_results import (
    ClauseRiskAssessment,
    ContractUnderstanding,
)


def test_valid_clause_risk_assessment():

    assessment = ClauseRiskAssessment(
        item_type="important_term",
        item_index=0,
        status="risk_identified",
        explanation="The clause creates a financial exposure.",
        related_risk_indices=[0],
    )

    assert assessment.item_type == "important_term"
    assert assessment.item_index == 0
    assert assessment.status == "risk_identified"
    assert assessment.related_risk_indices == [0]


def test_assessment_rejects_negative_item_index():

    with pytest.raises(ValidationError):

        ClauseRiskAssessment(
            item_type="important_term",
            item_index=-1,
            status="requires_review",
            explanation="Insufficient information.",
        )


def test_assessment_rejects_invalid_status():

    with pytest.raises(ValidationError):

        ClauseRiskAssessment(
            item_type="important_term",
            item_index=0,
            status="safe",
            explanation="No risk.",
        )


def test_assessment_rejects_invalid_item_type():

    with pytest.raises(ValidationError):

        ClauseRiskAssessment(
            item_type="risk",
            item_index=0,
            status="risk_identified",
            explanation="Potential exposure.",
        )


def test_assessment_rejects_negative_risk_index():

    with pytest.raises(ValidationError):

        ClauseRiskAssessment(
            item_type="important_term",
            item_index=0,
            status="risk_identified",
            explanation="Potential exposure.",
            related_risk_indices=[-1],
        )


def test_contract_understanding_defaults_assessments():

    understanding = ContractUnderstanding(
        contract_title="Test Agreement",
        contract_type="Service Agreement",
        contract_purpose="Testing",
        summary="Test contract",
        parties=[],
        represented_party="ABC Technologies",
        represented_party_role="Customer",
        effective_date=None,
        expiry_date=None,
        governing_law=None,
        jurisdiction=None,
        important_terms=[],
        main_responsibilities=[],
        observations=[],
        missing_information=[],
        overall_explanation="Test explanation",
    )

    assert understanding.clause_risk_assessments == []


def test_contract_understanding_accepts_assessments():

    understanding = ContractUnderstanding(
        contract_title="Test Agreement",
        contract_type="Service Agreement",
        contract_purpose="Testing",
        summary="Test contract",
        parties=[],
        represented_party="ABC Technologies",
        represented_party_role="Customer",
        effective_date=None,
        expiry_date=None,
        governing_law=None,
        jurisdiction=None,
        important_terms=[],
        main_responsibilities=[],
        observations=[],
        missing_information=[],
        overall_explanation="Test explanation",
        clause_risk_assessments=[
            {
                "item_type": "important_term",
                "item_index": 0,
                "status": "requires_review",
                "explanation": "Requires legal review.",
                "related_risk_indices": [],
            }
        ],
    )

    assert len(understanding.clause_risk_assessments) == 1
