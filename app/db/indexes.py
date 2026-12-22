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
        "login_codes",
    ]

    for collection_name in collections:

        if collection_name not in existing:
            await db.create_collection(collection_name)

    # Soft delete: give records saved before the voided field existed
    # voided=False. Reads use {"voided": {"$ne": True}}, so they work
    # either way; this keeps the field present on every record.
    for collection in (
        db.contracts,
        db.analyses,
        db.contract_obligations,
        db.contract_lifecycle,
    ):
        await collection.update_many(
            {"voided": {"$exists": False}},
            {"$set": {"voided": False}}
        )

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

    # One Lexita account per Google account; most users have none.
    await db.users.create_index(
        [("google_sub", ASCENDING)],
        unique=True,
        partialFilterExpression={"google_sub": {"$type": "string"}}
    )

    # One-time codes that finish a Google sign-in.
    await db.login_codes.create_index(
        [("code_hash", ASCENDING)],
        unique=True
    )

    await db.login_codes.create_index(
        [("expires_at", ASCENDING)],
        expireAfterSeconds=0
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
        [("user_id", ASCENDING), ("session_id", ASCENDING)]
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

    await db.contract_lifecycle.create_index(
    [("lifecycle_record_id", 1)],
    unique=True,
    name="unique_lifecycle_record_id",
    )

    await db.contract_lifecycle.create_index(
        [
            ("analysis_id", 1),
            ("user_id", 1),
            ("fingerprint", 1),
        ],
        unique=True,
        name="unique_analysis_user_lifecycle_fingerprint",
    )

    await db.contract_lifecycle.create_index(
        [
            ("contract_id", 1),
            ("user_id", 1),
            ("created_at", -1),
        ],
        name="contract_user_lifecycle_created",
    )

    await db.contract_lifecycle.create_index(
        [
            ("analysis_id", 1),
            ("user_id", 1),
            ("created_at", -1),
        ],
        name="analysis_user_lifecycle_created",
    )

    await db.contract_lifecycle.create_index(
        [
            ("user_id", 1),
            ("record_type", 1),
        ],
        name="user_lifecycle_record_type",
    )

    print("Database collections and indexes initialized.")