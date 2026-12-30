from pydantic import (
    BaseModel,
    Field,
)


class LoginRequest(BaseModel):
    email: str = Field(
        min_length=3,
        max_length=255,
    )
    password: str = Field(
        min_length=1,
        max_length=500,
    )


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(
        min_length=1,
        max_length=500,
    )
    new_password: str = Field(
        min_length=1,
        max_length=500,
    )


class TokenResponse(BaseModel):
    access_token: str
    token_type: str


class CurrentUserResponse(BaseModel):
    id: int
    email: str
    role: str
    is_active: bool
    employee_id: int | None
