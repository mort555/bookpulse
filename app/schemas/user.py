from datetime import datetime

from app.core.enum import Roles
from pydantic import BaseModel, EmailStr, field_validator


def _validate_password_strength(password: str) -> str:
    if (
        len(password) < 10
        or not any(character.isalpha() for character in password)
        or not any(character.isdigit() for character in password)
    ):
        raise ValueError(
            "Password must be at least 10 characters and include a letter and a digit"
        )
    return password


class UserCreationSchema(BaseModel):
    username: str
    email: EmailStr
    password: str
    full_name: str | None = None
    weekly_report: bool = True

    @field_validator("password")
    @classmethod
    def validate_password(cls, password: str) -> str:
        return _validate_password_strength(password)


class UserLoginSchema(BaseModel):
    email: EmailStr
    password: str


class ForgotPasswordSchema(BaseModel):
    email: EmailStr


class ResetPasswordSchema(BaseModel):
    token: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, password: str) -> str:
        return _validate_password_strength(password)


class UserResponseSchema(BaseModel):
    id: int
    username: str
    email: EmailStr
    is_active: bool
    full_name: str | None = None
    role: Roles
    weekly_report: bool
    created_at: datetime

    class Config:
        from_attributes = True


class UserUpdateSchema(BaseModel):
    username: str | None = None
    email: EmailStr | None = None
    role: Roles | None = None
    full_name: str | None = None

    @field_validator("username", "email", "role", mode="before")
    @classmethod
    def reject_null_values(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field cannot be null")
        return value
