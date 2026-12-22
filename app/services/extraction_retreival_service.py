
from app.db.session import get_database
from app.db.soft_delete import NOT_VOIDED


async def get_contract_extraction(
    contract_id: str,
    user_id: str,
    skip: int = 0,
    limit: int = 50
) -> dict | None:

    db = get_database()

    # 1. Find the contract and verify ownership.
    contract = await db.contracts.find_one({
        **NOT_VOIDED,
        "contract_id": contract_id,
        "user_id": user_id
    })

    if not contract:
        return None

    extraction = contract.get("extraction", {})

    extraction_id = extraction.get("extraction_id")

    # 2. No chunks exist if extraction has not completed.
    if not extraction_id:
        return {
            "contract": contract,
            "chunks": [],
            "total_chunks": 0,
            "skip": skip,
            "limit": limit
        }

    # 3. Count chunks belonging to the active extraction.
    query = {
        "contract_id": contract_id,
        "user_id": user_id,
        "extraction_id": extraction_id
    }

    total_chunks = await db.contract_chunks.count_documents(query)

    # 4. Retrieve chunks in their original order.
    cursor = (
        db.contract_chunks
        .find(query, {
            "_id": 0,
            "chunk_index": 1,
            "source_location": 1,
            "page_number": 1,
            "text": 1
        })
        .sort("chunk_index", 1)
        .skip(skip)
        .limit(limit)
    )

    chunks = await cursor.to_list(length=limit)

    return {
        "contract": contract,
        "chunks": chunks,
        "total_chunks": total_chunks,
        "skip": skip,
        "limit": limit
    }
