from datetime import datetime, timezone
from uuid import uuid4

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

    # Accounts created with Google may have no password.
    if not user.get("password_hash") or not verify_password(
        password,
        user["password_hash"]
    ):
        return None

    if not user.get("is_active", False):
        return None

    return user


MAX_USER_AGENT_LENGTH = 512


async def create_user_tokens(
    user_id: str,
    session_id: str | None = None,
    user_agent: str | None = None,
    ip_address: str | None = None,
    signed_in_at: datetime | None = None,
) -> dict:
    """Issue an access/refresh token pair for one sign-in (session).

    A new sign-in gets a new session_id. Renewing or re-issuing the
    tokens of an existing sign-in passes its session_id and original
    sign-in time, so the device keeps one identity in the device list.
    """

    db = get_database()

    now = datetime.now(timezone.utc)
    session_id = session_id or str(uuid4())

    access_token = create_access_token(user_id, session_id)

    refresh_token = create_refresh_token()

    token_document = {
        "user_id": user_id,
        "session_id": session_id,
        "token_hash": hash_refresh_token(refresh_token),
        "user_agent": (user_agent or "")[:MAX_USER_AGENT_LENGTH] or None,
        "ip_address": ip_address,
        "signed_in_at": signed_in_at or now,
        "last_used_at": now,
        "created_at": now,
        "expires_at": get_refresh_token_expiry()
    }

    await db.refresh_tokens.insert_one(token_document)

    return {
        "access_token": access_token,
        "refresh_token": refresh_token
    }


async def refresh_user_tokens(
    refresh_token: str,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> dict | None:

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

    # Same sign-in, new tokens: keep its identity and sign-in time.
    return await create_user_tokens(
        user["user_id"],
        session_id=stored_token.get("session_id"),
        user_agent=user_agent or stored_token.get("user_agent"),
        ip_address=ip_address or stored_token.get("ip_address"),
        signed_in_at=(
            stored_token.get("signed_in_at")
            or stored_token.get("created_at")
        ),
    )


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


class IncorrectPasswordError(ValueError):
    """The current password given for a password change was wrong."""


async def update_user_profile(
    user_id: str,
    name: str
) -> dict | None:

    db = get_database()

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "name": name,
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    return await get_user_by_id(user_id)


async def revoke_all_refresh_tokens(user_id: str) -> int:

    db = get_database()

    result = await db.refresh_tokens.delete_many({
        "user_id": user_id
    })

    return result.deleted_count


async def change_user_password(
    user_id: str,
    current_password: str,
    new_password: str,
    session_id: str | None = None,
    user_agent: str | None = None,
    ip_address: str | None = None,
) -> dict:
    """Change the password, sign out every other session, and return
    a fresh token pair so the caller stays signed in as the same
    device."""

    user = await get_user_by_id(user_id)

    if not user or not user.get("password_hash") or not verify_password(
        current_password,
        user["password_hash"]
    ):
        raise IncorrectPasswordError("The current password is incorrect.")

    db = get_database()

    await db.users.update_one(
        {"user_id": user_id},
        {"$set": {
            "password_hash": hash_password(new_password),
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    current = None
    if session_id:
        current = await db.refresh_tokens.find_one({
            "user_id": user_id,
            "session_id": session_id
        })

    await revoke_all_refresh_tokens(user_id)

    return await create_user_tokens(
        user_id,
        session_id=session_id,
        user_agent=user_agent or (current or {}).get("user_agent"),
        ip_address=ip_address or (current or {}).get("ip_address"),
        signed_in_at=(current or {}).get("signed_in_at"),
    )


async def set_first_password(user_id: str, new_password: str) -> bool:
    """Add a password to an account that has none (created with
    Google). Never replaces one: that needs the current password."""

    db = get_database()

    result = await db.users.update_one(
        {"user_id": user_id, "password_hash": None},
        {"$set": {
            "password_hash": hash_password(new_password),
            "updated_at": datetime.now(timezone.utc)
        }}
    )

    return result.matched_count > 0


def _session_id_of(token: dict) -> str:
    # Sign-ins from before sessions were recorded have no session_id;
    # they are identified by the start of their (already hashed) token.
    return token.get("session_id") or f"legacy-{token['token_hash'][:24]}"


def _as_utc(value):
    if isinstance(value, datetime) and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


async def list_user_sessions(
    user_id: str,
    current_session_id: str | None
) -> list[dict]:
    """Every live sign-in of the user, this device first, then the
    most recently active."""

    db = get_database()

    now = datetime.now(timezone.utc)

    tokens = await db.refresh_tokens.find({
        "user_id": user_id,
        "expires_at": {"$gt": now}
    }).to_list(length=500)

    sessions = []
    for token in tokens:
        session_id = _session_id_of(token)
        created = _as_utc(token.get("created_at"))
        sessions.append({
            "session_id": session_id,
            "user_agent": token.get("user_agent"),
            "ip_address": token.get("ip_address"),
            "signed_in_at": _as_utc(token.get("signed_in_at")) or created,
            "last_used_at": _as_utc(token.get("last_used_at")) or created,
            "expires_at": _as_utc(token.get("expires_at")),
            "current": (
                current_session_id is not None
                and session_id == current_session_id
            ),
        })

    sessions.sort(
        key=lambda item: (
            not item["current"],
            -(item["last_used_at"].timestamp()
              if item["last_used_at"] else 0),
        )
    )
    return sessions


async def revoke_session(user_id: str, session_id: str) -> bool:
    """Sign one device out. Only the user's own sessions can match."""

    db = get_database()

    tokens = await db.refresh_tokens.find({
        "user_id": user_id
    }).to_list(length=500)

    hashes = [
        token["token_hash"]
        for token in tokens
        if _session_id_of(token) == session_id
    ]

    if not hashes:
        return False

    result = await db.refresh_tokens.delete_many({
        "user_id": user_id,
        "token_hash": {"$in": hashes}
    })

    return result.deleted_count > 0


async def revoke_other_sessions(
    user_id: str,
    current_session_id: str
) -> int:
    """Sign out every device except this one."""

    db = get_database()

    # $ne also matches sign-ins with no session_id (older ones).
    result = await db.refresh_tokens.delete_many({
        "user_id": user_id,
        "session_id": {"$ne": current_session_id}
    })

    return result.deleted_count
