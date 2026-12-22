import jwt
import hashlib
import secrets

from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash


from datetime import timedelta

from app.core.config import settings


password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:

    return password_hash.hash(password)


def verify_password(
    plain_password: str,
    hashed_password: str
) -> bool:

    return password_hash.verify(
        plain_password,
        hashed_password
    )


def create_access_token(
    user_id: str,
    session_id: str | None = None
) -> str:

    now = datetime.now(timezone.utc)

    expires_at = now + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )

    payload = {
        "sub": user_id,
        "type": "access",
        "iat": now,
        "exp": expires_at
    }

    # Ties the access token to its sign-in (refresh token), so the
    # API can tell which session a request comes from.
    if session_id:
        payload["sid"] = session_id

    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM
    )

def create_refresh_token() -> str:
    """
    Generate a cryptographically secure random refresh token.
    """

    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    """
    Hash a refresh token before storing it in MongoDB.
    """

    return hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()


def get_refresh_token_expiry():
    """
    Calculate the refresh token expiration datetime.
    """

    return datetime.now(timezone.utc) + timedelta(
        days=settings.REFRESH_TOKEN_EXPIRE_DAYS
    )