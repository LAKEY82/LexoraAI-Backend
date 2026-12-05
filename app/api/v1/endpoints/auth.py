from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.user import (
    UserRegisterRequest,
    UserLoginRequest,
    UserResponse,
    TokenResponse,
    RefreshTokenRequest
)

from app.services.auth_service import (
    register_user,
    authenticate_user,
    create_user_tokens,
    refresh_user_tokens,
    revoke_refresh_token
)

from app.api.dependencies import get_current_user
from app.core.config import settings


# The "/auth" prefix and tag are set in app/api/v1/router.py,
# like every other endpoint file.
router = APIRouter()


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

        return {
            "user_id": user["user_id"],
            "name": user["name"],
            "email": user["email"],
            "is_active": user["is_active"]
        }

    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error)
        )


@router.post(
    "/login",
    response_model=TokenResponse
)
async def login(data: UserLoginRequest):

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
        user_id=user["user_id"]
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

    return {
        "user_id": current_user["user_id"],
        "name": current_user["name"],
        "email": current_user["email"],
        "is_active": current_user["is_active"]
    }


@router.post(
    "/refresh",
    response_model=TokenResponse
)
async def refresh(data: RefreshTokenRequest):

    tokens = await refresh_user_tokens(
        refresh_token=data.refresh_token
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