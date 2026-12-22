from app.db.session import get_database
from app.models.analysis import create_analysis_document
from app.db.soft_delete import NOT_VOIDED


class ContractNotFoundError(Exception):
    """Raised when the contract does not exist or is not owned by the user."""


class ExtractionNotCompletedError(Exception):
    """Raised when the contract has not been successfully extracted."""


class ExtractionIdMissingError(Exception):
    """Raised when a completed extraction has no extraction ID."""


async def create_contract_analysis(
    contract_id: str,
    user_id: str,
    company_context: dict,
    analysis_type: str = "full",
) -> dict:
    """
    Create a new analysis record for an owned contract.

    The analysis is linked to the contract's current completed extraction.
    """

    db = get_database()

    # 1. Find the contract and verify ownership in the same query.
    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id,
        "user_id": user_id,
    })

    if not contract:
        raise ContractNotFoundError(
            "Contract not found or you do not have permission to access it."
        )

    # 2. Confirm that extraction has completed.
    extraction = contract.get("extraction", {})

    if extraction.get("status") != "completed":
        raise ExtractionNotCompletedError(
            "The contract must be successfully extracted before analysis."
        )

    # 3. Get the extraction ID.
    extraction_id = extraction.get("extraction_id")

    if not extraction_id:
        raise ExtractionIdMissingError(
            "The completed extraction does not have an extraction ID."
        )

    # 4. Build the analysis document.
    analysis_document = create_analysis_document(
        contract_id=contract_id,
        user_id=user_id,
        extraction_id=extraction_id,
        company_context=company_context,
        analysis_type=analysis_type,
    )

    # 5. Save the analysis record in MongoDB.
    await db.analyses.insert_one(analysis_document)

    return analysis_document

class AnalysisNotFoundError(Exception):
    """Raised when an analysis does not exist or is not owned by the user."""


async def get_contract_analyses(
    contract_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 20,
) -> list[dict]:
    """
    Retrieve analyses belonging to a user's contract.
    """

    db = get_database()

    cursor = (
        db.analyses.find({
            **NOT_VOIDED,
            "contract_id": contract_id,
            "user_id": user_id,
        })
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )

    return await cursor.to_list(length=limit)


REPORT_STATUS_FILTERS = {
    "completed": ["completed"],
    "failed": ["failed"],
    "in_progress": ["queued", "processing"],
}

# Only the fields a report list needs: the full result can be large.
_REPORT_PROJECTION = {
    "_id": 0,
    "analysis_id": 1,
    "contract_id": 1,
    "status": 1,
    "created_at": 1,
    "completed_at": 1,
    "progress": 1,
    "company_context.company_name": 1,
    "company_context.represented_party_name": 1,
    "result.risk_summary": 1,
    "result.conflict_report.total_conflicts": 1,
    "result.obligations_summary.total_obligations": 1,
}


def _build_report_item(analysis: dict, filenames: dict) -> dict:
    context = analysis.get("company_context") or {}
    result = analysis.get("result") or {}
    risk_summary = result.get("risk_summary") or {}
    conflict_report = result.get("conflict_report") or {}
    obligations = result.get("obligations_summary") or {}

    return {
        "analysis_id": analysis["analysis_id"],
        "contract_id": analysis["contract_id"],
        "contract_filename": filenames.get(analysis["contract_id"]),
        "status": analysis["status"],
        "created_at": analysis["created_at"],
        "completed_at": analysis.get("completed_at"),
        "progress": analysis.get("progress") or {},
        "company_name": context.get("company_name"),
        "represented_party_name": context.get("represented_party_name"),
        "overall_risk_level": risk_summary.get("overall_risk_level"),
        "highest_risk_score": risk_summary.get("highest_risk_score"),
        "total_risks": risk_summary.get("total_risks"),
        "total_conflicts": conflict_report.get("total_conflicts"),
        "total_obligations": obligations.get("total_obligations"),
    }


async def get_user_analysis_reports(
    user_id: str,
    skip: int = 0,
    limit: int = 20,
    status_filter: str | None = None,
) -> dict:
    """
    List every analysis the user owns, newest first, with the
    contract filename and headline figures for each report.
    """

    db = get_database()

    query: dict = {**NOT_VOIDED, "user_id": user_id}

    if status_filter:
        query["status"] = {"$in": REPORT_STATUS_FILTERS[status_filter]}

    total = await db.analyses.count_documents(query)

    cursor = (
        db.analyses.find(query, _REPORT_PROJECTION)
        .sort([("created_at", -1), ("analysis_id", 1)])
        .skip(skip)
        .limit(limit)
    )
    analyses = await cursor.to_list(length=limit)

    contract_ids = list({item["contract_id"] for item in analyses})
    filenames: dict = {}

    if contract_ids:
        contracts = await db.contracts.find(
            {**NOT_VOIDED, "contract_id": {"$in": contract_ids}, "user_id": user_id},
            {"_id": 0, "contract_id": 1, "original_filename": 1},
        ).to_list(length=len(contract_ids))

        filenames = {
            contract["contract_id"]: contract.get("original_filename")
            for contract in contracts
        }

    return {
        "total": total,
        "skip": skip,
        "limit": limit,
        "reports": [
            _build_report_item(analysis, filenames)
            for analysis in analyses
        ],
    }


async def get_analysis_by_id(
    analysis_id: str,
    user_id: str,
) -> dict:
    """
    Retrieve one analysis while enforcing ownership.
    """

    db = get_database()

    analysis = await db.analyses.find_one({
        **NOT_VOIDED,
        "analysis_id": analysis_id,
        "user_id": user_id,
    })

    if not analysis:
        raise AnalysisNotFoundError(
            "Analysis not found or you do not have permission to access it."
        )

    return analysis