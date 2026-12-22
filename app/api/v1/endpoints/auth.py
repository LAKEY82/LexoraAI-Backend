from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.schemas.user import (
    UserRegisterRequest,
    UserLoginRequest,
    UserResponse,
    TokenResponse,
    RefreshTokenRequest,
    UserUpdateRequest,
    PasswordChangeRequest,
    PasswordSetRequest,
    SessionListResponse,
)

from app.services.auth_service import (
    register_user,
    authenticate_user,
    create_user_tokens,
    refresh_user_tokens,
    revoke_refresh_token,
    update_user_profile,
    change_user_password,
    set_first_password,
    revoke_all_refresh_tokens,
    IncorrectPasswordError,
    list_user_sessions,
    revoke_session,
    revoke_other_sessions,
)

from app.api.dependencies import get_current_user
from app.core.config import settings


# The "/auth" prefix and tag are set in app/api/v1/router.py,
# like every other endpoint file.
router = APIRouter()


def _client_details(request: Request) -> dict:
    # Shown in the user's device list. The IP is the direct peer's
    # address; behind a reverse proxy this is the proxy's address.
    return {
        "user_agent": request.headers.get("user-agent"),
        "ip_address": request.client.host if request.client else None,
    }


def _user_response(user: dict) -> dict:
    return {
        "user_id": user["user_id"],
        "name": user["name"],
        "email": user["email"],
        "is_active": user["is_active"],
        "has_password": bool(user.get("password_hash"))
    }


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED
)
async def register(data: UserRegisterRequest):

    try:
        user = await register_user(
            name=data.name,
            email=data.email,
            password=data.password
        )

        return _user_response(user)

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        )


@router.post(
    "/login",
    response_model=TokenResponse
)
async def login(data: UserLoginRequest, request: Request):

    user = await authenticate_user(
        email=data.email,
        password=data.password
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password."
        )

    tokens = await create_user_tokens(
        user_id=user["user_id"],
        **_client_details(request)
    )

    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }


@router.get(
    "/me",
    response_model=UserResponse
)
async def get_me(
    current_user: dict = Depends(get_current_user)
):

    return _user_response(current_user)


@router.post(
    "/refresh",
    response_model=TokenResponse
)
async def refresh(data: RefreshTokenRequest, request: Request):

    tokens = await refresh_user_tokens(
        refresh_token=data.refresh_token,
        **_client_details(request)
    )

    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or revoked refresh token."
        )

    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }


@router.post("/logout")
async def logout(
    data: RefreshTokenRequest,
    current_user: dict = Depends(get_current_user)
):

    revoked = await revoke_refresh_token(
        refresh_token=data.refresh_token,
        user_id=current_user["user_id"]
    )

    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Refresh token not found or already revoked."
        )

    return {
        "message": "Successfully logged out."
    }


@router.patch(
    "/me",
    response_model=UserResponse
)
async def update_me(
    data: UserUpdateRequest,
    current_user: dict = Depends(get_current_user)
):

    user = await update_user_profile(
        user_id=current_user["user_id"],
        name=data.name
    )

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    return _user_response(user)


@router.post(
    "/change-password",
    response_model=TokenResponse
)
async def change_password(
    data: PasswordChangeRequest,
    request: Request,
    current_user: dict = Depends(get_current_user)
):

    try:
        tokens = await change_user_password(
            user_id=current_user["user_id"],
            current_password=data.current_password,
            new_password=data.new_password,
            session_id=current_user.get("session_id"),
            **_client_details(request)
        )

    except IncorrectPasswordError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error)
        )

    return {
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "token_type": "bearer",
        "expires_in": settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    }


@router.post("/set-password")
async def set_password(
    data: PasswordSetRequest,
    current_user: dict = Depends(get_current_user)
):

    if not await set_first_password(
        user_id=current_user["user_id"],
        new_password=data.new_password
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account already has a password. Change it instead."
        )

    return {
        "message": "Password set."
    }


@router.post("/logout-all")
async def logout_all(
    current_user: dict = Depends(get_current_user)
):

    revoked = await revoke_all_refresh_tokens(
        current_user["user_id"]
    )

    return {
        "message": "Signed out of all devices.",
        "revoked_sessions": revoked
    }


@router.get(
    "/sessions",
    response_model=SessionListResponse
)
async def list_sessions(
    current_user: dict = Depends(get_current_user)
):

    current_session_id = current_user.get("session_id")

    sessions = await list_user_sessions(
        user_id=current_user["user_id"],
        current_session_id=current_session_id
    )

    return {
        "sessions": sessions,
        "current_identified": current_session_id is not None
    }


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    current_user: dict = Depends(get_current_user)
):

    revoked = await revoke_session(
        user_id=current_user["user_id"],
        session_id=session_id
    )

    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found or already signed out."
        )

    return {
        "message": "Device signed out.",
        "current": session_id == current_user.get("session_id")
    }


@router.post("/sessions/revoke-others")
async def delete_other_sessions(
    current_user: dict = Depends(get_current_user)
):

    current_session_id = current_user.get("session_id")

    if not current_session_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This device can't be identified yet. "
                "Sign out, sign in again and retry."
            )
        )

    revoked = await revoke_other_sessions(
        user_id=current_user["user_id"],
        current_session_id=current_session_id
    )

    return {
        "message": "Signed out of all other devices.",
        "revoked_sessions": revoked
    }
