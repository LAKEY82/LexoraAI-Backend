from datetime import datetime, timezone
from uuid import uuid4


def create_user_document(
    name: str,
    email: str,
    password_hash: str | None,
    google_sub: str | None = None
) -> dict:

    now = datetime.now(timezone.utc)

    user = {
        "user_id": str(uuid4()),

        "name": name,
        "email": email.lower().strip(),

        # None for accounts created with Google that never set one.
        "password_hash": password_hash,

        "is_active": True,

        "created_at": now,
        "updated_at": now
    }

    # Google's permanent id for this person, only on linked accounts.
    if google_sub:
        user["google_sub"] = google_sub

    return user
