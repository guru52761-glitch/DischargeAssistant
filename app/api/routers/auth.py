from __future__ import annotations

import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_client_ip, get_current_user, staff_mfa_required
from app.core.config import get_settings
from app.core.encryption import get_encryptor, safe_decrypt_text
from app.core.security import (
    create_access_token,
    create_purpose_token,
    decode_purpose_token,
    generate_opaque_token,
    generate_totp_secret,
    hash_password,
    hash_token,
    totp_provisioning_uri,
    validate_password_strength,
    verify_password,
    verify_totp_code,
)
from app.db.models.enums import ConsentType, UserRole
from app.db.models.identity import Consent, PatientProfile, User, UserSession
from app.db.session import get_db
from app.schemas.auth import (
    ConsentUpdateRequest,
    LoginRequest,
    MfaDisableRequest,
    MfaEnrollResponse,
    MfaVerifyRequest,
    RegisterRequest,
    TokenResponse,
    UserMeResponse,
    VerifyEmailRequest,
)
from app.services.audit import record_audit
from app.services.mailer import get_mailer

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE_NAME = "da_refresh_token"
CSRF_COOKIE_NAME = "da_csrf_token"
EMAIL_VERIFY_PURPOSE = "email_verify"
MFA_ENROLL_PURPOSE = "mfa_enroll"


# ---------------------------------------------------------------------------
# Simple in-process login throttle (SECURITY.md §2: rate limits + lockout)
# ---------------------------------------------------------------------------
class _LoginThrottle:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {}

    def _key(self, email: str, ip: str | None) -> str:
        return f"{email}|{ip or '-'}"

    def check(self, email: str, ip: str | None) -> None:
        settings = get_settings()
        window = settings.login_lockout_minutes * 60
        now = time.time()
        with self._lock:
            attempts = [t for t in self._failures.get(self._key(email, ip), []) if now - t < window]
            self._failures[self._key(email, ip)] = attempts
            if len(attempts) >= settings.login_max_failures:
                retry_in = int(window - (now - attempts[0])) // 60 + 1
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many failed sign-in attempts. Try again in about {retry_in} minute(s).",
                )

    def fail(self, email: str, ip: str | None) -> None:
        with self._lock:
            self._failures.setdefault(self._key(email, ip), []).append(time.time())

    def reset(self, email: str, ip: str | None) -> None:
        with self._lock:
            self._failures.pop(self._key(email, ip), None)


login_throttle = _LoginThrottle()


def _user_me(user: User) -> UserMeResponse:
    return UserMeResponse(
        id=user.id,
        email=user.email,
        full_name=safe_decrypt_text(user.full_name),
        role=user.role,
        email_verified=user.email_verified_at is not None,
        mfa_enabled=user.mfa_secret is not None,
        mfa_required=staff_mfa_required(user),
        created_at=user.created_at,
    )


def _set_session_cookies(response: Response, refresh_token: str) -> None:
    settings = get_settings()
    max_age = settings.refresh_token_days * 86400
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=max_age,
        path="/api/v1/auth",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=generate_opaque_token(16),
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=max_age,
        path="/",
    )


def _token_response(user: User, access_token: str) -> TokenResponse:
    settings = get_settings()
    return TokenResponse(
        access_token=access_token,
        expires_in=settings.access_token_minutes * 60,
        user_id=user.id,
        role=user.role,
        mfa_enabled=user.mfa_secret is not None,
        email_verified=user.email_verified_at is not None,
        user=_user_me(user),
    )


def _issue_session(db: Session, user: User, request: Request, response: Response) -> TokenResponse:
    settings = get_settings()
    raw_refresh = generate_opaque_token(32)
    session = UserSession(
        user_id=user.id,
        refresh_token_hash=hash_token(raw_refresh),
        user_agent=request.headers.get("user-agent"),
        ip_address=get_client_ip(request),
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days),
    )
    db.add(session)
    db.flush()
    _set_session_cookies(response, raw_refresh)
    return _token_response(user, create_access_token(user.id, user.role.value))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    settings = get_settings()
    if body.role == UserRole.PLATFORM_ADMIN:
        code = settings.platform_admin_signup_code
        if not code:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Platform admin self-registration is disabled. Ask an existing platform admin, "
                    "or create one on the server with: python -m app.cli create-admin"
                ),
            )
        if not body.admin_signup_code or not secrets.compare_digest(body.admin_signup_code, code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid platform admin signup code",
            )
    if not body.accept_terms:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You must accept the terms and data-processing consent to create an account.",
        )
    pw_error = validate_password_strength(body.password)
    if pw_error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=pw_error)

    email = str(body.email).strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Try signing in instead.",
        )

    enc = get_encryptor()
    now = datetime.now(timezone.utc)
    user = User(
        email=email,
        phone=enc.encrypt_text(body.phone) if body.phone else None,
        password_hash=hash_password(body.password),
        full_name=enc.encrypt_text(body.full_name) or "",
        role=body.role,
        email_verified_at=now if settings.email_auto_verify else None,
    )
    db.add(user)
    db.flush()

    if body.role == UserRole.PATIENT:
        db.add(
            PatientProfile(
                user_id=user.id,
                preferred_language=body.preferred_language,
                timezone=body.timezone,
            )
        )

    db.add(Consent(user_id=user.id, consent_type=ConsentType.TERMS, version="v1", granted_at=now))
    db.add(Consent(user_id=user.id, consent_type=ConsentType.DATA_PROCESSING, version="v1", granted_at=now))

    if user.email_verified_at is None:
        token = create_purpose_token(str(user.id), EMAIL_VERIFY_PURPOSE, minutes=24 * 60)
        get_mailer().send_verification_email(user.email, token)

    record_audit(
        db,
        action="user.register",
        entity_type="user",
        entity_id=user.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"role": user.role.value},
    )
    token_resp = _issue_session(db, user, request, response)
    db.commit()
    response.status_code = status.HTTP_201_CREATED
    return token_resp


@router.post("/login", response_model=TokenResponse)
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    ip = get_client_ip(request)
    login_throttle.check(body.email, ip)

    user = db.scalar(select(User).where(User.email == body.email))
    if not user or user.deleted_at is not None or not verify_password(body.password, user.password_hash):
        login_throttle.fail(body.email, ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated")

    # MFA is only checked for accounts that have completed MFA enrollment.
    if user.mfa_secret is not None:
        if not body.totp_code:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="MFA code required",
                headers={"X-MFA-Required": "true"},
            )
        secret = safe_decrypt_text(user.mfa_secret)
        if not secret or not verify_totp_code(secret, body.totp_code):
            login_throttle.fail(body.email, ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid MFA code",
                headers={"X-MFA-Required": "true"},
            )

    login_throttle.reset(body.email, ip)
    user.last_login_at = datetime.now(timezone.utc)
    record_audit(
        db,
        action="user.login",
        entity_type="user",
        entity_id=user.id,
        actor_user_id=user.id,
        ip_address=ip,
    )
    token_resp = _issue_session(db, user, request, response)
    db.commit()
    return token_resp


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    da_refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> TokenResponse:
    if not da_refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in")

    sess = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_token(da_refresh_token)))
    if not sess:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session not found")

    now = datetime.now(timezone.utc)
    # Token reuse detection: if already revoked, revoke all sessions for this user
    if sess.revoked_at is not None:
        for active in db.scalars(
            select(UserSession).where(UserSession.user_id == sess.user_id, UserSession.revoked_at.is_(None))
        ).all():
            active.revoked_at = now
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked")

    expires_at = sess.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")

    user = db.get(User, sess.user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account inactive")

    settings = get_settings()
    new_raw = generate_opaque_token(32)
    new_sess = UserSession(
        user_id=user.id,
        refresh_token_hash=hash_token(new_raw),
        user_agent=request.headers.get("user-agent"),
        ip_address=get_client_ip(request),
        expires_at=now + timedelta(days=settings.refresh_token_days),
    )
    db.add(new_sess)
    db.flush()
    sess.revoked_at = now
    sess.replaced_by = new_sess.id
    _set_session_cookies(response, new_raw)
    db.commit()
    return _token_response(user, create_access_token(user.id, user.role.value))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    request: Request,
    response: Response,
    da_refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> Response:
    """Revoke the refresh session. Works even when the access token has expired."""
    if da_refresh_token:
        sess = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_token(da_refresh_token)))
        if sess and sess.revoked_at is None:
            sess.revoked_at = datetime.now(timezone.utc)
            record_audit(
                db,
                action="user.logout",
                entity_type="user",
                entity_id=sess.user_id,
                actor_user_id=sess.user_id,
                ip_address=get_client_ip(request),
            )
            db.commit()
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(REFRESH_COOKIE_NAME, path="/api/v1/auth")
    resp.delete_cookie(CSRF_COOKIE_NAME, path="/")
    return resp


@router.post("/verify-email")
def verify_email(
    body: VerifyEmailRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    try:
        payload = decode_purpose_token(body.token, EMAIL_VERIFY_PURPOSE)
        user = db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification link is invalid or expired") from exc
    if not user:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification link is invalid or expired")
    if user.email_verified_at is None:
        user.email_verified_at = datetime.now(timezone.utc)
        record_audit(
            db,
            action="user.email_verified",
            entity_type="user",
            entity_id=user.id,
            actor_user_id=user.id,
            ip_address=get_client_ip(request),
        )
        db.commit()
    return {"status": "verified"}


@router.post("/verify-email/resend")
def resend_verification(user: User = Depends(get_current_user)) -> dict[str, str]:
    if user.email_verified_at is not None:
        return {"status": "already_verified"}
    token = create_purpose_token(str(user.id), EMAIL_VERIFY_PURPOSE, minutes=24 * 60)
    sent = get_mailer().send_verification_email(user.email, token)
    if not sent:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery is not configured on this server (SMTP_HOST).",
        )
    return {"status": "sent"}


@router.post("/mfa/enroll", response_model=MfaEnrollResponse)
def mfa_enroll(user: User = Depends(get_current_user)) -> MfaEnrollResponse:
    """Start MFA enrollment. MFA is NOT enabled until /mfa/verify succeeds, so an
    abandoned enrollment can never lock the user out."""
    if user.mfa_secret is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is already enabled")
    secret = generate_totp_secret()
    enrollment_token = create_purpose_token(
        str(user.id),
        MFA_ENROLL_PURPOSE,
        minutes=15,
        extra={"s": get_encryptor().encrypt_text(secret)},
    )
    return MfaEnrollResponse(
        secret=secret,
        provisioning_uri=totp_provisioning_uri(secret, user.email),
        enrollment_token=enrollment_token,
    )


@router.post("/mfa/verify")
def mfa_verify(
    body: MfaVerifyRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    code = body.code.replace(" ", "")
    if body.enrollment_token:
        try:
            payload = decode_purpose_token(body.enrollment_token, MFA_ENROLL_PURPOSE)
            if payload.get("sub") != str(user.id):
                raise jwt.InvalidTokenError("subject mismatch")
            secret = get_encryptor().decrypt_text(payload["s"]) or ""
        except (jwt.PyJWTError, KeyError, ValueError) as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enrollment expired. Start again.") from exc
        if not verify_totp_code(secret, code):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That code is not correct. Check your authenticator app.")
        user.mfa_secret = get_encryptor().encrypt_text(secret)
        record_audit(
            db,
            action="user.mfa_enabled",
            entity_type="user",
            entity_id=user.id,
            actor_user_id=user.id,
            ip_address=get_client_ip(request),
        )
        db.commit()
        return {"verified": True, "mfa_enabled": True}

    if not user.mfa_secret:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA is not enabled")
    if not verify_totp_code(safe_decrypt_text(user.mfa_secret), code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    return {"verified": True, "mfa_enabled": True}


@router.post("/mfa/disable")
def mfa_disable(
    body: MfaDisableRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    if not user.mfa_secret:
        return {"mfa_enabled": False}
    if not verify_totp_code(safe_decrypt_text(user.mfa_secret), body.code.replace(" ", "")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid MFA code")
    user.mfa_secret = None
    record_audit(
        db,
        action="user.mfa_disabled",
        entity_type="user",
        entity_id=user.id,
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
    )
    db.commit()
    return {"mfa_enabled": False}


@router.get("/me", response_model=UserMeResponse)
def me(user: User = Depends(get_current_user)) -> UserMeResponse:
    return _user_me(user)


@router.get("/consents")
def list_consents(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, bool]:
    active = db.scalars(
        select(Consent).where(Consent.user_id == user.id, Consent.withdrawn_at.is_(None))
    ).all()
    granted = {c.consent_type.value for c in active}
    return {ct.value: ct.value in granted for ct in ConsentType}


@router.post("/consents")
def update_consent(
    body: ConsentUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    existing = db.scalars(
        select(Consent).where(
            Consent.user_id == user.id,
            Consent.consent_type == body.consent_type,
            Consent.withdrawn_at.is_(None),
        )
    ).all()
    if body.granted:
        if not existing:
            db.add(Consent(user_id=user.id, consent_type=body.consent_type, version=body.version, granted_at=now))
    else:
        for c in existing:
            c.withdrawn_at = now

    record_audit(
        db,
        action="user.consent_updated",
        entity_type="consent",
        entity_id=uuid.uuid4(),
        actor_user_id=user.id,
        ip_address=get_client_ip(request),
        details={"consent_type": body.consent_type.value, "granted": body.granted},
    )
    db.commit()
    return {"status": "granted" if body.granted else "withdrawn"}
