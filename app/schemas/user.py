from pydantic import BaseModel, EmailStr, Field, ConfigDict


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


class TokenResponse(BaseModel):

    access_token: str
    refresh_token: str

    token_type: str = "bearer"
    expires_in: int

class RefreshTokenRequest(BaseModel):

    refresh_token: str = Field(
        min_length=20
    )