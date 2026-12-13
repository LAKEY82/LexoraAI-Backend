from pymongo import ASCENDING, DESCENDING

from app.db.session import get_database


async def initialize_database():
    """
    Create application collections and indexes.
    """

    db = get_database()

    # Create collections if they don't exist.
    existing = await db.list_collection_names()

    collections = [
        "users",
        "contracts",
        "analyses",
        "refresh_tokens",
        "contract_chunks",
        "contract_obligations",
    
    ]

    for collection_name in collections:

        if collection_name not in existing:
            await db.create_collection(collection_name)

    # Contracts collection.
    await db.contracts.create_index(
        [("contract_id", ASCENDING)],
        unique=True
    )

    await db.contracts.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)]
    )

    # Users collection.
    await db.users.create_index(
        [("email", ASCENDING)],
        unique=True
    )

    # Analyses collection.
    await db.analyses.create_index(
        [("contract_id", ASCENDING)]
    )

    await db.analyses.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)]
    )

    # Refresh token collection.
    await db.refresh_tokens.create_index(
        [("user_id", ASCENDING)]
    )

    await db.refresh_tokens.create_index(
        [("expires_at", ASCENDING)],
        expireAfterSeconds=0
    )
    await db.refresh_tokens.create_index(
    [("token_hash", ASCENDING)],
    unique=True
    )
    await db.contract_chunks.create_index(
    [
        ("contract_id", ASCENDING),
        ("extraction_id", ASCENDING),
        ("chunk_index", ASCENDING)
    ],
    unique=True
)

    await db.contract_chunks.create_index(
        [
            ("user_id", ASCENDING),
            ("contract_id", ASCENDING)
        ]
    )

        # Contract obligations.

    await db.contract_obligations.create_index(
        [
            ("obligation_id", ASCENDING),
        ],
        unique=True,
    )

    await db.contract_obligations.create_index(
        [
            ("analysis_id", ASCENDING),
            ("user_id", ASCENDING),
            ("fingerprint", ASCENDING),
        ],
        unique=True,
    )

    await db.contract_obligations.create_index(
        [
            ("contract_id", ASCENDING),
            ("user_id", ASCENDING),
            ("created_at", DESCENDING),
        ],
    )

    await db.contract_obligations.create_index(
        [
            ("analysis_id", ASCENDING),
            ("user_id", ASCENDING),
            ("status", ASCENDING),
        ],
    )

    await db.contract_obligations.create_index(
        [
            ("user_id", ASCENDING),
            ("status", ASCENDING),
        ],
    )

    # Deadlines page and dashboard: dated obligations, soonest first.
    await db.contract_obligations.create_index(
        [
            ("user_id", ASCENDING),
            ("analysis_id", ASCENDING),
            ("deadline_type", ASCENDING),
            ("deadline_date", ASCENDING),
        ],
    )

    print("Database collections and indexes initialized.")