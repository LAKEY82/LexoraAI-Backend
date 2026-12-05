from datetime import datetime, timezone
from uuid import uuid4


def create_user_document(
    name: str,
    email: str,
    password_hash: str
) -> dict:

    now = datetime.now(timezone.utc)

    return {
        "user_id": str(uuid4()),

        "name": name,
        "email": email.lower().strip(),

        "password_hash": password_hash,

        "is_active": True,

        "created_at": now,
        "updated_at": now
    }