from app.db.session import get_database
from app.models.analysis import create_analysis_document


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
            "contract_id": contract_id,
            "user_id": user_id,
        })
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )

    return await cursor.to_list(length=limit)


async def get_analysis_by_id(
    analysis_id: str,
    user_id: str,
) -> dict:
    """
    Retrieve one analysis while enforcing ownership.
    """

    db = get_database()

    analysis = await db.analyses.find_one({
        "analysis_id": analysis_id,
        "user_id": user_id,
    })

    if not analysis:
        raise AnalysisNotFoundError(
            "Analysis not found or you do not have permission to access it."
        )

    return analysis