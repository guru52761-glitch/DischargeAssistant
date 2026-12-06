from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.db.models.enums import ConsentType, UserRole


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)
    phone: str | None = None
    role: UserRole = UserRole.PATIENT
    preferred_language: str = "en-IN"
    timezone: str = "Asia/Kolkata"
    accept_terms: bool = True
    # Required only when registering a platform_admin (PLATFORM_ADMIN_SIGNUP_CODE)
    admin_signup_code: str | None = None

    @field_validator("full_name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Full name is required")
        return v


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)
    totp_code: str | None = None

    @field_validator("email")
    @classmethod
    def _normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("totp_code")
    @classmethod
    def _normalize_code(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.replace(" ", "").strip()
        return v or None


class UserMeResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr | str
    full_name: str
    role: UserRole
    email_verified: bool
    mfa_enabled: bool
    mfa_required: bool = False
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: uuid.UUID
    role: UserRole
    mfa_enabled: bool
    email_verified: bool
    user: UserMeResponse | None = None


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10)


class MfaEnrollResponse(BaseModel):
    secret: str
    provisioning_uri: str
    enrollment_token: str


class MfaVerifyRequest(BaseModel):
    code: str = Field(min_length=6, max_length=8)
    enrollment_token: str | None = None


class MfaDisableRequest(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class ConsentUpdateRequest(BaseModel):
    consent_type: ConsentType
    version: str = "v1"
    granted: bool = True
