from datetime import datetime, timedelta, timezone

from app.db.session import get_database
from app.db.soft_delete import NOT_VOIDED
from app.models.contracts import create_contract_document


async def create_contract(
    contract_data: dict,
    user_id: str | None = None
) -> dict:
    """
    Save contract metadata in MongoDB.

    Returns the saved contract in API format.
    """

    db = get_database()

    # Build the MongoDB document.
    contract = create_contract_document(
        contract_id=contract_data["contract_id"],
        original_filename=contract_data["original_filename"],
        storage_bucket=contract_data["storage_bucket"],
        storage_path=contract_data["storage_path"],
        content_type=contract_data["content_type"],
        size_bytes=contract_data["size_bytes"],
        user_id=user_id
    )

    # Insert the contract into MongoDB.
    # insert_one adds the generated "_id" to the contract dict,
    # so there is no need to read it back from the database.
    await db.contracts.insert_one(contract)

    return serialize_contract(contract)


async def get_contract_by_id(contract_id: str) -> dict | None:
    """
    Retrieve a contract using its unique contract ID.

    Returns None if the contract doesn't exist.
    """

    db = get_database()

    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id
    })

    if contract is None:
        return None

    return serialize_contract(contract)


def _build_query(user_id: str | None) -> dict:
    """
    Build the MongoDB filter, optionally limited to one user.
    """

    query = dict(NOT_VOIDED)

    if user_id is not None:
        query["user_id"] = user_id

    return query


async def list_contracts(
    user_id: str | None = None,
    limit: int = 20,
    skip: int = 0
) -> list[dict]:
    """
    Retrieve contracts with pagination, newest first.
    """

    db = get_database()

    cursor = (
        db.contracts
        .find(_build_query(user_id))
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )

    contracts = await cursor.to_list(length=limit)

    return [serialize_contract(contract) for contract in contracts]


async def count_contracts(user_id: str | None = None) -> int:
    """
    Count all contracts (for the "total" field of a paginated list).
    """

    db = get_database()

    return await db.contracts.count_documents(_build_query(user_id))


def serialize_contract(contract: dict) -> dict:
    """
    Convert MongoDB contract document into API response format.
    """

    return {
        "id": str(contract["_id"]),

        "contract_id": contract["contract_id"],

        "original_filename": contract["original_filename"],

        "storage_bucket": contract["storage"]["bucket"],

        "storage_path": contract["storage"]["path"],

        "content_type": contract["content_type"],

        "size_bytes": contract["size_bytes"],

        "status": contract["status"],

        "created_at": contract["created_at"]
    }


# ---------- Delete (soft) ----------

# An analysis still "running" with no progress for this long was cut off
# (e.g. by a server restart) and no longer blocks deleting its contract.
STALE_ANALYSIS_AFTER = timedelta(minutes=30)

ACTIVE_ANALYSIS_STATUSES = ("queued", "processing")


class ContractInUseError(Exception):
    """An analysis of the contract is still running."""


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def void_contract(contract_id: str, user_id: str) -> dict | None:
    """
    Soft-delete a contract: set voided=True on it and on its analyses,
    obligations and lifecycle records. Nothing is removed, including
    the stored file and the text chunks, so it can be restored.

    Returns None when the user has no such contract, or it is already
    voided.
    """

    db = get_database()
    owned = {"contract_id": contract_id, "user_id": user_id}

    contract = await db.contracts.find_one({**owned, **NOT_VOIDED})

    if contract is None:
        return None

    stale_before = datetime.now(timezone.utc) - STALE_ANALYSIS_AFTER

    async for analysis in db.analyses.find({
        **owned,
        **NOT_VOIDED,
        "status": {"$in": list(ACTIVE_ANALYSIS_STATUSES)},
    }):
        updated_at = analysis.get("updated_at") or analysis.get("created_at")

        if updated_at is None or _as_utc(updated_at) > stale_before:
            raise ContractInUseError(
                "This contract is being analysed. Delete it once the "
                "analysis has finished."
            )

    now = datetime.now(timezone.utc)
    voided = {"$set": {"voided": True, "voided_at": now}}

    # Derived records first, the contract last: if this stops partway,
    # the contract is still listed and deleting it again finishes the job.
    analyses = await db.analyses.update_many({**owned, **NOT_VOIDED}, voided)
    obligations = await db.contract_obligations.update_many(
        {**owned, **NOT_VOIDED}, voided
    )
    lifecycle = await db.contract_lifecycle.update_many(
        {**owned, **NOT_VOIDED}, voided
    )

    await db.contracts.update_one(
        owned,
        {"$set": {"voided": True, "voided_at": now, "updated_at": now}},
    )

    return {
        "contract_id": contract_id,
        "original_filename": contract.get("original_filename", ""),
        "voided": True,
        "voided_at": now,
        "voided_records": {
            "analyses": analyses.modified_count,
            "obligations": obligations.modified_count,
            "lifecycle_records": lifecycle.modified_count,
        },
    }
