
from app.schemas.analysis_results import ContractRisk


def calculate_risk_score(
    likelihood: int,
    impact: int
) -> dict:
    """
    Calculate a risk score using a 5x5 risk matrix.

    The score and classification are determined by Python,
    not by the AI model.
    """

    if not 1 <= likelihood <= 5:
        raise ValueError("Likelihood must be between 1 and 5.")

    if not 1 <= impact <= 5:
        raise ValueError("Impact must be between 1 and 5.")

    score = likelihood * impact

    if score <= 4:
        level = "low"
    elif score <= 9:
        level = "moderate"
    elif score <= 16:
        level = "high"
    else:
        level = "critical"

    return {
        "risk_score": score,
        "risk_level": level
    }


def score_contract_risks(
    risks: list[dict]
) -> list[dict]:
    """
    Calculate scores for all synthesized contract risks.

    AI-provided risk scores and levels are never trusted.
    """

    scored_risks = []

    for risk in risks:
        risk_data = dict(risk)

        calculated = calculate_risk_score(
            likelihood=risk_data["likelihood"],
            impact=risk_data["impact"]
        )

        risk_data.update(calculated)

        # Validate the complete result against the schema.
        validated = ContractRisk.model_validate(risk_data)

        scored_risks.append(validated.model_dump())

    return scored_risks


def calculate_overall_risk_level(
    risks: list[dict]
) -> dict:
    """
    Summarize the contract's risk profile without
    averaging away serious individual risks.
    """

    if not risks:
        return {
            "overall_risk_level": "not_assessed",
            "highest_risk_score": None,
            "total_risks": 0
        }

    scored_risks = score_contract_risks(risks)

    highest_risk = max(
        scored_risks,
        key=lambda risk: risk["risk_score"]
    )

    return {
        "overall_risk_level": highest_risk["risk_level"],
        "highest_risk_score": highest_risk["risk_score"],
        "total_risks": len(scored_risks)
    }
