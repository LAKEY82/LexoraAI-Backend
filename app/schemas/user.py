from datetime import datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)


class UserRegisterRequest(BaseModel):

    name: str = Field(
        min_length=2,
        max_length=100
    )

    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=128
    )


class UserLoginRequest(BaseModel):

    email: EmailStr

    password: str = Field(
        min_length=8,
        max_length=128
    )


class UserResponse(BaseModel):

    model_config = ConfigDict(from_attributes=True)

    user_id: str
    name: str
    email: EmailStr
    is_active: bool
    # False for accounts created with Google that never set a password.
    has_password: bool = True


class TokenResponse(BaseModel):

    access_token: str
    refresh_token: str

    token_type: str = "bearer"
    expires_in: int

class RefreshTokenRequest(BaseModel):

    refresh_token: str = Field(
        min_length=20
    )


class UserUpdateRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    name: str = Field(
        min_length=2,
        max_length=100
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2:
            raise ValueError("Name must have at least 2 characters.")
        return value


class PasswordChangeRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(
        min_length=1,
        max_length=128
    )

    new_password: str = Field(
        min_length=8,
        max_length=128
    )

    @model_validator(mode="after")
    def new_password_differs(self):
        if self.new_password == self.current_password:
            raise ValueError(
                "The new password must be different from the current one."
            )
        return self


class PasswordSetRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    new_password: str = Field(
        min_length=8,
        max_length=128
    )


class GoogleExchangeRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=20, max_length=200)
    verifier: str = Field(min_length=43, max_length=128)


class GoogleLinkRequest(BaseModel):

    model_config = ConfigDict(extra="forbid")

    link_token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=128)


class GoogleExchangeResponse(BaseModel):

    # "password_required": an account with this email already exists and
    # its password is needed once, sent with link_token.
    status: Literal["signed_in", "password_required"]
    tokens: TokenResponse | None = None
    link_token: str | None = None
    email: EmailStr


class SessionResponse(BaseModel):

    session_id: str
    user_agent: str | None = None
    ip_address: str | None = None
    signed_in_at: datetime | None = None
    last_used_at: datetime | None = None
    expires_at: datetime | None = None
    current: bool = False


class SessionListResponse(BaseModel):

    sessions: list[SessionResponse]
    # False when this request's token predates session tracking, so the
    # current device can't be identified until it next renews.
    current_identified: bool
