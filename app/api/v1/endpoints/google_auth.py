from urllib.parse import urlencode

from fastapi import APIRouter, Cookie, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse

from app.api.v1.endpoints.auth import _client_details
from app.core.config import settings
from app.schemas.user import (
    GoogleExchangeRequest,
    GoogleExchangeResponse,
    GoogleLinkRequest,
)
from app.services.auth_service import create_user_tokens
from app.services.google_auth_service import (
    TRANSACTION_LIFETIME,
    GoogleSignInError,
    IncorrectLinkPasswordError,
    InvalidLoginCodeError,
    exchange_login_code,
    finish_google_sign_in,
    link_google_account,
    start_google_sign_in,
)


# The "/auth/google" prefix is set in app/api/v1/router.py.
router = APIRouter()

COOKIE_NAME = "lexita_google_sign_in"
COOKIE_PATH = "/api/v1/auth/google"


def _to_frontend(**result: str) -> RedirectResponse:
    # After "#", so the code never reaches server logs or Referer headers.
    response = RedirectResponse(
        f"{settings.FRONTEND_URL.rstrip('/')}/auth/google"
        f"#{urlencode(result)}",
        status_code=status.HTTP_303_SEE_OTHER,
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/login", response_class=RedirectResponse)
async def google_login(
    challenge: str = Query(pattern=r"^[A-Za-z0-9_-]{43}$")
):
    """Open this in the browser (not with fetch) to start."""

    try:
        url, transaction = start_google_sign_in(challenge)
    except GoogleSignInError as error:
        return _to_frontend(error=error.code)

    response = RedirectResponse(url, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        COOKIE_NAME,
        transaction,
        max_age=int(TRANSACTION_LIFETIME.total_seconds()),
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.GOOGLE_REDIRECT_URI.startswith("https://"),
        # "lax" still sends it when Google redirects back here.
        samesite="lax",
    )
    return response


@router.get("/callback", response_class=RedirectResponse)
async def google_callback(
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    transaction: str | None = Cookie(default=None, alias=COOKIE_NAME),
):
    """Google sends the browser here."""

    if error:
        response = _to_frontend(
            error="cancelled" if error == "access_denied" else "failed"
        )
    else:
        try:
            response = _to_frontend(
                code=await finish_google_sign_in(code, state, transaction)
            )
        except GoogleSignInError as problem:
            response = _to_frontend(error=problem.code)

    response.delete_cookie(COOKIE_NAME, path=COOKIE_PATH)
    return response


async def _signed_in(user: dict, request: Request) -> dict:
    tokens = await create_user_tokens(
        user_id=user["user_id"],
        **_client_details(request)
    )
    return {
        "status": "signed_in",
        "email": user["email"],
        "tokens": {
            **tokens,
            "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        },
    }


@router.post("/exchange", response_model=GoogleExchangeResponse)
async def google_exchange(data: GoogleExchangeRequest, request: Request):

    try:
        user, link_token = await exchange_login_code(
            data.code,
            data.verifier
        )
    except InvalidLoginCodeError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )

    if link_token:
        return {
            "status": "password_required",
            "email": user["email"],
            "link_token": link_token,
        }

    return await _signed_in(user, request)


@router.post("/link", response_model=GoogleExchangeResponse)
async def google_link(data: GoogleLinkRequest, request: Request):

    try:
        user = await link_google_account(data.link_token, data.password)
    except IncorrectLinkPasswordError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )
    except InvalidLoginCodeError as error:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=str(error)
        )

    return await _signed_in(user, request)
