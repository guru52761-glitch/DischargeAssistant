from __future__ import annotations

import uuid

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import decode_access_token
from app.db.models.enums import UserRole
from app.db.models.identity import User
from app.db.session import get_db

bearer_scheme = HTTPBearer(auto_error=False)


def get_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Please sign in to continue",
        )
    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has expired. Please sign in again.",
        ) from exc

    user = db.get(User, user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account inactive or not found",
        )
    return user


def require_verified_email(user: User = Depends(get_current_user)) -> User:
    if user.email_verified_at is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address first (check your inbox for the verification link).",
        )
    return user


STAFF_ROLES = {UserRole.DOCTOR, UserRole.HOSPITAL_ADMIN, UserRole.PLATFORM_ADMIN}


def staff_mfa_required(user: User) -> bool:
    """True when this user's role must have MFA for privileged actions (REQUIRE_STAFF_MFA)."""
    return get_settings().require_staff_mfa and user.role in STAFF_ROLES


def require_mfa_if_staff(user: User = Depends(get_current_user)) -> User:
    """Privileged staff actions need MFA when REQUIRE_STAFF_MFA is on. Login is never blocked."""
    if staff_mfa_required(user) and user.mfa_secret is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enable two-factor authentication (Settings → Security) to use this feature.",
        )
    return user


def require_role(*roles: UserRole):
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            allowed = ", ".join(r.value.replace("_", " ") for r in roles)
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This action is only available to: {allowed}",
            )
        if staff_mfa_required(user) and user.mfa_secret is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Enable two-factor authentication (Settings → Security) to use this feature.",
            )
        return user

    return _checker
