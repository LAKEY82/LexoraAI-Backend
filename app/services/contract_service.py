from app.db.session import get_database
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
        "contract_id": contract_id
    })

    if contract is None:
        return None

    return serialize_contract(contract)


def _build_query(user_id: str | None) -> dict:
    """
    Build the MongoDB filter, optionally limited to one user.
    """

    query = {}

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
