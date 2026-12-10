"""Request and response schemas for identity endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.auth.enums import RoleName

# EmailStr requires `email-validator`; use a constrained string to avoid that dependency.
Email = str


class PasswordMixin(BaseModel):
    password: str = Field(min_length=12, max_length=128)


class SignupRequest(PasswordMixin):
    email: Email = Field(min_length=5, max_length=320)
    full_name: str = Field(min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    business_name: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20)


class LogoutRequest(RefreshRequest):
    pass


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class ForgotPasswordRequest(BaseModel):
    email: Email


class ForgotPasswordResult(BaseModel):
    accepted: bool = True
    # Development-only: returned so the flow can be exercised without an email provider.
    dev_reset_token: str | None = None


class ResetPasswordRequest(PasswordMixin):
    token: str


class InvitationCreateRequest(BaseModel):
    email: Email
    role: RoleName
    message: str | None = Field(default=None, max_length=500)


class AcceptInvitationRequest(PasswordMixin):
    token: str
    full_name: str = Field(min_length=2, max_length=200)
    phone: str | None = Field(default=None, max_length=40)
    business_name: str | None = Field(default=None, max_length=200)


class InvitationResult(BaseModel):
    id: uuid.UUID
    email: str
    role: RoleName
    status: str
    expires_at: datetime
    invite_token: str | None = None


class UserResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: RoleName
    is_active: bool
    is_verified: bool
    created_at: datetime


class MeResult(UserResult):
    retailer_id: uuid.UUID | None = None
    sales_representative_id: uuid.UUID | None = None
