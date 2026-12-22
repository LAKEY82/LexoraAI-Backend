"""Sign in with Google, handled entirely by this API.

1. start_google_sign_in: send the browser to Google. What must come back
   unchanged (state, nonce, PKCE verifier) travels in a signed, HttpOnly
   cookie, so only the browser that started can finish.
2. finish_google_sign_in: Google sends the browser back with a code. It is
   exchanged and verified here, and the frontend gets a short-lived,
   one-time login code instead of tokens in a URL.
3. exchange_login_code: the frontend trades that code for a normal session.
   The code only works with the secret ("verifier") kept by the browser tab
   that started, so a leaked or planted link is useless.
"""

import asyncio
import base64
import hashlib
import hmac
import logging
import secrets

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt

from pymongo.errors import DuplicateKeyError

from app.core.config import settings
from app.core.security import verify_password
from app.db.session import get_database
from app.models.user import create_user_document


logger = logging.getLogger(__name__)

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]

# Time to pick an account at Google, to load the frontend page, and to
# type the Lexita password when linking.
TRANSACTION_LIFETIME = timedelta(minutes=10)
LOGIN_CODE_LIFETIME = timedelta(minutes=2)
LINK_LIFETIME = timedelta(minutes=10)
MAX_LINK_ATTEMPTS = 5

# Caches Google's public keys between sign-ins.
_google_keys = jwt.PyJWKClient(GOOGLE_KEYS_URL, timeout=10)


class GoogleSignInError(Exception):
    """Sign-in can't continue. `code` tells the frontend what to say."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class InvalidLoginCodeError(ValueError):
    """The one-time code is wrong, used, expired or from another browser."""


class IncorrectLinkPasswordError(ValueError):
    """The Lexita password given to link a Google account was wrong."""


def google_is_configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# ---------- 1. To Google ----------

def start_google_sign_in(challenge: str) -> tuple[str, str]:
    """Return Google's sign-in address and the cookie value to set."""

    if not google_is_configured():
        raise GoogleSignInError("unavailable")

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    google_verifier = secrets.token_urlsafe(48)

    transaction = jwt.encode(
        {
            "type": "google_sign_in",
            "state": state,
            "nonce": nonce,
            "google_verifier": google_verifier,
            "challenge": challenge,
            "exp": datetime.now(timezone.utc) + TRANSACTION_LIFETIME,
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    query = urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge(google_verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })

    return f"{GOOGLE_AUTHORIZE_URL}?{query}", transaction


# ---------- 2. Back from Google ----------

def _read_transaction(transaction: str | None, state: str | None) -> dict:
    try:
        payload = jwt.decode(
            transaction or "",
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.InvalidTokenError:
        raise GoogleSignInError("expired")

    if payload.get("type") != "google_sign_in" or not hmac.compare_digest(
        payload["state"].encode("utf-8"),
        (state or "").encode("utf-8"),
    ):
        raise GoogleSignInError("expired")

    return payload


async def _fetch_id_token(code: str, google_verifier: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(GOOGLE_TOKEN_URL, data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "code_verifier": google_verifier,
            })
        body = response.json()
    except (httpx.HTTPError, ValueError) as error:
        logger.warning(
            "Google token request failed: %s", type(error).__name__
        )
        raise GoogleSignInError("failed")

    if response.status_code != 200 or "id_token" not in body:
        # Google's error name only (e.g. invalid_client), never tokens.
        logger.warning(
            "Google token request refused: %s %s",
            response.status_code,
            body.get("error"),
        )
        raise GoogleSignInError("failed")

    return body["id_token"]


def _google_signing_key(id_token: str):
    return _google_keys.get_signing_key_from_jwt(id_token).key


async def _verify_id_token(id_token: str, nonce: str) -> dict:
    try:
        # The key lookup may do blocking network I/O.
        key = await asyncio.to_thread(_google_signing_key, id_token)
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=settings.GOOGLE_CLIENT_ID,
            issuer=GOOGLE_ISSUERS,
            leeway=60,
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
    except jwt.PyJWTError as error:
        logger.warning("Google ID token rejected: %s", type(error).__name__)
        raise GoogleSignInError("failed")

    if not hmac.compare_digest(
        str(claims.get("nonce", "")).encode("utf-8"),
        nonce.encode("utf-8"),
    ):
        raise GoogleSignInError("failed")

    return claims


def _display_name(claims: dict, email: str) -> str:
    name = " ".join(str(claims.get("name") or "").split())[:100]
    if len(name) >= 2:
        return name
    return email.split("@")[0][:100]


async def _resolve_user(claims: dict) -> tuple[dict, bool]:
    """Find or create the Lexita user for a verified Google identity.

    Returns (user, needs_password). Accounts are matched on Google's
    permanent id ("sub"); an email match alone never signs anyone in.
    """

    db = get_database()
    google_sub = claims["sub"]

    user = await db.users.find_one({"google_sub": google_sub})
    if user:
        if not user.get("is_active", False):
            raise GoogleSignInError("inactive")
        return user, False

    email = str(claims.get("email") or "").lower().strip()
    if not email or claims.get("email_verified") is not True:
        raise GoogleSignInError("unverified")

    user = await db.users.find_one({"email": email})
    if user:
        if not user.get("is_active", False):
            raise GoogleSignInError("inactive")
        if user.get("google_sub") or not user.get("password_hash"):
            # Same address, but a different Google account.
            raise GoogleSignInError("conflict")
        # Lexita doesn't verify emails at sign-up, so the owner proves
        # the existing account is theirs with its password, once.
        return user, True

    user = create_user_document(
        name=_display_name(claims, email),
        email=email,
        password_hash=None,
        google_sub=google_sub,
    )
    try:
        await db.users.insert_one(user)
    except DuplicateKeyError:
        # Signed up in another tab a moment ago; trying again finds it.
        raise GoogleSignInError("failed")

    return user, False


async def _store_code(kind: str, lifetime: timedelta, **fields) -> str:
    code = secrets.token_urlsafe(32)
    await get_database().login_codes.insert_one({
        "code_hash": _hash(code),
        "kind": kind,
        "expires_at": datetime.now(timezone.utc) + lifetime,
        **fields,
    })
    return code


async def finish_google_sign_in(
    code: str | None,
    state: str | None,
    transaction: str | None,
) -> str:
    """Verify Google's answer and return a one-time login code."""

    if not google_is_configured():
        raise GoogleSignInError("unavailable")

    started = _read_transaction(transaction, state)
    if not code:
        raise GoogleSignInError("failed")

    id_token = await _fetch_id_token(code, started["google_verifier"])
    claims = await _verify_id_token(id_token, started["nonce"])
    user, needs_password = await _resolve_user(claims)

    return await _store_code(
        "login",
        LOGIN_CODE_LIFETIME,
        challenge=started["challenge"],
        user_id=user["user_id"],
        google_sub=claims["sub"],
        needs_password=needs_password,
    )


# ---------- 3. Frontend exchange ----------

async def _active_user(user_id: str) -> dict:
    user = await get_database().users.find_one({
        "user_id": user_id,
        "is_active": True,
    })
    if not user:
        raise InvalidLoginCodeError("This account is unavailable.")
    return user


async def exchange_login_code(
    code: str,
    verifier: str
) -> tuple[dict, str | None]:
    """Use up a login code. Returns (user, link_token).

    With a link_token the user is NOT signed in yet: they must confirm
    their Lexita password through link_google_account.
    """

    stored = await get_database().login_codes.find_one_and_delete({
        "code_hash": _hash(code),
        "kind": "login",
        "expires_at": {"$gt": datetime.now(timezone.utc)},
    })

    if not stored or not hmac.compare_digest(
        stored["challenge"].encode("utf-8"),
        pkce_challenge(verifier).encode("utf-8"),
    ):
        raise InvalidLoginCodeError(
            "This Google sign-in has expired. Please try again."
        )

    user = await _active_user(stored["user_id"])

    if not stored["needs_password"]:
        return user, None

    link_token = await _store_code(
        "link",
        LINK_LIFETIME,
        user_id=user["user_id"],
        google_sub=stored["google_sub"],
        attempts=0,
    )
    return user, link_token


async def link_google_account(link_token: str, password: str) -> dict:
    """Connect Google to an existing account after a password check."""

    db = get_database()
    expired = InvalidLoginCodeError(
        "This request has expired or had too many attempts. "
        "Please start again with Google."
    )

    # Count the attempt before checking it, so parallel guesses count too.
    stored = await db.login_codes.find_one_and_update(
        {
            "code_hash": _hash(link_token),
            "kind": "link",
            "expires_at": {"$gt": datetime.now(timezone.utc)},
            "attempts": {"$lt": MAX_LINK_ATTEMPTS},
        },
        {"$inc": {"attempts": 1}},
    )
    if not stored:
        raise expired

    user = await _active_user(stored["user_id"])

    if not user.get("password_hash") or not verify_password(
        password,
        user["password_hash"]
    ):
        raise IncorrectLinkPasswordError("The password is incorrect.")

    try:
        # None also matches accounts that have no google_sub field.
        result = await db.users.update_one(
            {"user_id": user["user_id"], "google_sub": None},
            {"$set": {
                "google_sub": stored["google_sub"],
                "updated_at": datetime.now(timezone.utc),
            }},
        )
    except DuplicateKeyError:
        raise expired
    if result.matched_count == 0:
        raise expired

    await db.login_codes.delete_one({"code_hash": stored["code_hash"]})
    return user
