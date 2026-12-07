
from datetime import datetime, timezone
from uuid import uuid4


def create_analysis_document(
    contract_id: str,
    user_id: str,
    extraction_id: str,
    company_context: dict,
    analysis_type: str = "full"
) -> dict:
    """
    Build a MongoDB document representing a contract analysis.
    """

    now = datetime.now(timezone.utc)

    return {
        "analysis_id": str(uuid4()),

        "contract_id": contract_id,
        "user_id": user_id,
        "extraction_id": extraction_id,

        "company_context": company_context,
        "analysis_type": analysis_type,

        "status": "queued",

        "progress": {
            "current_stage": "queued",
            "stage_label": "Waiting to start",
            "completed_stages": 0,
            "total_stages": 5,
            "percentage": 0,
            "failed_stage": None,
        },

        "result": None,
        "error": None,

        "created_at": now,
        "updated_at": now,
        "completed_at": None
    }
