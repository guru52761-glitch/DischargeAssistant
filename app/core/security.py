from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from app.core.config import get_settings

_ph = PasswordHasher()

COMMON_BREACHED_PASSWORDS = {
    "1234567890",
    "password123",
    "qwerty12345",
    "letmein1234",
    "admin123456",
    "welcome1234",
}


def validate_password_strength(password: str) -> str | None:
    """Return an error message if password fails policy, else None."""
    if len(password) < 10:
        return "Password must be at least 10 characters long."
    if password.lower() in COMMON_BREACHED_PASSWORDS:
        return "Password is too common. Choose a stronger password."
    return None


def hash_password(password: str) -> str:
    """Hash a password with Argon2id."""
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def hash_token(token: str) -> str:
    """Return hex SHA-256 digest of a secret token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a URL-safe random token."""
    return secrets.token_urlsafe(nbytes)


def create_access_token(user_id: uuid.UUID, role: str) -> str:
    """Create a short-lived JWT access token."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.access_token_minutes)).timestamp()),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    if payload.get("purpose"):
        raise jwt.InvalidTokenError("Not an access token")
    return payload


def generate_totp_secret() -> str:
    """Generate a base32 TOTP secret for MFA."""
    return pyotp.random_base32()


def verify_totp_code(secret: str, code: str) -> bool:
    """Verify a 6-digit TOTP code with a 1-step tolerance window."""
    totp = pyotp.TOTP(secret)
    return bool(totp.verify(code, valid_window=1))


def totp_provisioning_uri(secret: str, email: str) -> str:
    """Build an otpauth:// provisioning URI for authenticator apps."""
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Discharge Assistant AI")


def create_purpose_token(subject: str, purpose: str, minutes: int, extra: dict[str, Any] | None = None) -> str:
    """Create a short-lived signed token for a single purpose (email verification,
    MFA enrollment). Purpose-scoped so it can never be used as an access token."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes)).timestamp()),
        **(extra or {}),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_purpose_token(token: str, purpose: str) -> dict[str, Any]:
    """Decode a purpose token; raises jwt.PyJWTError if invalid, expired or wrong purpose."""
    settings = get_settings()
    payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    if payload.get("purpose") != purpose:
        raise jwt.InvalidTokenError("Token purpose mismatch")
    return payload
