"""Reusable question sets for the decisions model."""

SUPPORT_TRIAGE = {
    "is_churn_risk": {
        "type": "noul",
        "instructions": "Is the customer likely to cancel?",
        "criteria": {"true": "Likely to cancel", "false": "Not likely to cancel"},
    },
    "department": {
        "type": "choice",
        "instructions": "Which team should handle this?",
        "criteria": {
            "billing": "Payments and refunds",
            "technical": "Bugs and outages",
            "sales": "New purchases",
        },
    },
    "urgency": {
        "type": "score",
        "instructions": "How urgent is this?",
        "criteria": ["Low", "Medium", "High"],
    },
}
