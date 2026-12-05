from datetime import datetime, timezone

from pymongo.errors import DuplicateKeyError

from app.db.session import get_database
from app.models.user import create_user_document
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
    get_refresh_token_expiry,
)


async def register_user(
    name: str,
    email: str,
    password: str
) -> dict:

    db = get_database()

    normalized_email = email.lower().strip()

    existing_user = await db.users.find_one({
        "email": normalized_email
    })

    if existing_user:
        raise ValueError("Email address is already registered.")

    password_hashed = hash_password(password)

    user = create_user_document(
        name=name,
        email=normalized_email,
        password_hash=password_hashed
    )

    try:
        await db.users.insert_one(user)

    except DuplicateKeyError:
        raise ValueError("Email address is already registered.")

    return user


async def authenticate_user(
    email: str,
    password: str
) -> dict | None:

    db = get_database()

    normalized_email = email.lower().strip()

    user = await db.users.find_one({
        "email": normalized_email
    })

    if not user:
        return None

    if not verify_password(
        password,
        user["password_hash"]
    ):
        return None

    if not user.get("is_active", False):
        return None

    return user


async def create_user_tokens(user_id: str) -> dict:

    db = get_database()

    access_token = create_access_token(user_id)

    refresh_token = create_refresh_token()

    token_document = {
        "user_id": user_id,
        "token_hash": hash_refresh_token(refresh_token),
        "created_at": datetime.now(timezone.utc),
        "expires_at": get_refresh_token_expiry()
    }

    await db.refresh_tokens.insert_one(token_document)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token
    }


async def refresh_user_tokens(refresh_token: str) -> dict | None:

    db = get_database()

    token_hash = hash_refresh_token(refresh_token)

    now = datetime.now(timezone.utc)

    # Atomically find and revoke the old refresh token.
    stored_token = await db.refresh_tokens.find_one_and_delete({
        "token_hash": token_hash,
        "expires_at": {"$gt": now}
    })

    if not stored_token:
        return None

    user = await db.users.find_one({
        "user_id": stored_token["user_id"],
        "is_active": True
    })

    if not user:
        return None

    return await create_user_tokens(user["user_id"])


async def revoke_refresh_token(refresh_token: str) -> bool:

    db = get_database()

    result = await db.refresh_tokens.delete_one({
        "token_hash": hash_refresh_token(refresh_token)
    })

    return result.deleted_count > 0


async def get_user_by_id(user_id: str) -> dict | None:

    db = get_database()

    return await db.users.find_one({
        "user_id": user_id
    })

async def revoke_refresh_token(
    refresh_token: str,
    user_id: str
) -> bool:

    db = get_database()

    result = await db.refresh_tokens.delete_one({
        "token_hash": hash_refresh_token(refresh_token),
        "user_id": user_id
    })

    return result.deleted_count > 0