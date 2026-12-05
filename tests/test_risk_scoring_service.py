
import pytest

from app.services.risk_scoring_service import (
    calculate_risk_score,
    score_contract_risks,
    calculate_overall_risk_level
)


@pytest.mark.parametrize(
    "likelihood,impact,expected_score,expected_level",
    [
        (1, 1, 1, "low"),
        (2, 2, 4, "low"),
        (3, 2, 6, "moderate"),
        (3, 3, 9, "moderate"),
        (4, 3, 12, "high"),
        (4, 4, 16, "high"),
        (5, 4, 20, "critical"),
        (5, 5, 25, "critical"),
    ]
)
def test_calculate_risk_score(
    likelihood,
    impact,
    expected_score,
    expected_level
):
    result = calculate_risk_score(
        likelihood,
        impact
    )

    assert result["risk_score"] == expected_score
    assert result["risk_level"] == expected_level


def test_invalid_likelihood():
    with pytest.raises(ValueError):
        calculate_risk_score(6, 3)


def test_invalid_impact():
    with pytest.raises(ValueError):
        calculate_risk_score(3, 0)


def test_score_contract_risks():
    risks = [
        {
            "title": "Automatic renewal",
            "category": "termination",
            "description": "Automatic contract renewal.",
            "why_it_is_a_risk": "The company may be committed to another term.",
            "potential_consequences": ["Unexpected financial commitment"],
            "affected_party": "ABC Company",
            "likelihood": 4,
            "impact": 5,
            "source_quote": "The agreement renews automatically.",
            "source_location": "page_4"
        }
    ]

    result = score_contract_risks(risks)

    assert len(result) == 1
    assert result[0]["risk_score"] == 20
    assert result[0]["risk_level"] == "critical"


def test_backend_overwrites_ai_score():
    risks = [
        {
            "title": "Unfavorable payment condition",
            "category": "financial",
            "description": "Payment condition is unfavorable.",
            "why_it_is_a_risk": "It may affect cash flow.",
            "potential_consequences": ["Cash flow problems"],
            "affected_party": "ABC Company",
            "likelihood": 4,
            "impact": 4,
            "risk_score": 2,
            "risk_level": "low",
            "source_quote": "Payment must be made in advance.",
            "source_location": "page_2"
        }
    ]

    result = score_contract_risks(risks)

    assert result[0]["risk_score"] == 16
    assert result[0]["risk_level"] == "high"


def test_overall_risk_uses_highest_individual_risk():
    risks = [
        {
            "title": "Small administrative issue",
            "category": "administrative",
            "description": "An administrative requirement.",
            "why_it_is_a_risk": "It could cause minor delays.",
            "potential_consequences": ["Minor delays"],
            "affected_party": "ABC Company",
            "likelihood": 2,
            "impact": 2,
            "source_quote": "Administrative records must be maintained.",
            "source_location": "page_1"
        },
        {
            "title": "Unlimited liability",
            "category": "liability",
            "description": "The agreement has no liability cap.",
            "why_it_is_a_risk": "The company may face substantial exposure.",
            "potential_consequences": ["Significant financial loss"],
            "affected_party": "ABC Company",
            "likelihood": 5,
            "impact": 5,
            "source_quote": "The party shall be liable for all losses.",
            "source_location": "page_5"
        }
    ]

    result = calculate_overall_risk_level(risks)

    assert result["overall_risk_level"] == "critical"
    assert result["highest_risk_score"] == 25
    assert result["total_risks"] == 2


def test_overall_risk_without_findings():
    result = calculate_overall_risk_level([])

    assert result["overall_risk_level"] == "not_assessed"
    assert result["highest_risk_score"] is None
    assert result["total_risks"] == 0
