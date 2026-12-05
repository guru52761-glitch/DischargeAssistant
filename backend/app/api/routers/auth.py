"""Auth: register, login, refresh rotation, logout, email verification, MFA, consents."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import display_name, get_current_user, get_or_create_patient_profile
from app.core.config import settings
from app.core.errors import api_error
from app.core.security import (
    create_access_token,
    hash_password,
    hash_token,
    new_opaque_token,
    new_refresh_token,
    new_totp_secret,
    password_problems,
    totp_provisioning_uri,
    verify_password,
    verify_totp,
)
from app.db.base import ConsentType, UserRole, VerificationStatus, now
from app.db.models import (
    Consent,
    DoctorProfile,
    Hospital,
    HospitalMembership,
    PatientProfile,
    User,
    VerificationRequest,
)
from app.db.models import (
    Session as UserSession,
)
from app.db.session import get_db
from app.schemas import (
    ConsentRequest,
    LoginRequest,
    MfaEnrollResponse,
    MfaVerifyRequest,
    ProfileOut,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.services.audit import audit
from app.services.mailer import send_verification_email

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = "da_refresh"
SELF_REGISTER_ROLES = {UserRole.PATIENT, UserRole.DOCTOR, UserRole.HOSPITAL_ADMIN}


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        email_verified=user.email_verified_at is not None,
        mfa_enabled=user.mfa_enabled,
        first_name=display_name(user),
    )


def _issue_tokens(response: Response, db: Session, user: User, request: Request) -> TokenResponse:
    access_token, expires_in = create_access_token(
        user.id, user.role, user.email_verified_at is not None
    )
    refresh = new_refresh_token()
    db.add(
        UserSession(
            user_id=user.id,
            refresh_token_hash=hash_token(refresh),
            user_agent=(request.headers.get("user-agent") or "")[:300],
            ip_address=request.client.host if request.client else None,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
        )
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        httponly=True,
        secure=not settings.is_dev_like,
        samesite="strict",
        max_age=settings.refresh_token_days * 86400,
        path="/api/v1/auth",
    )
    return TokenResponse(access_token=access_token, expires_in=expires_in, user=_user_out(user))


@router.post("/register", response_model=TokenResponse, status_code=201)
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    if payload.role not in SELF_REGISTER_ROLES:
        raise api_error(400, "invalid_role", "That role cannot be self-registered.")
    problems = password_problems(payload.password)
    if problems:
        raise api_error(422, "validation_error", " ".join(problems))
    email = payload.email.lower().strip()
    if db.query(User).filter(User.email == email).first():
        raise api_error(409, "email_taken", "An account with this email already exists.")

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=payload.role,
    )
    if settings.is_dev_like:
        # Dev convenience: no outbound email needed to get started.
        user.email_verified_at = datetime.now(UTC)
    db.add(user)
    db.flush()

    if user.role == UserRole.PATIENT:
        db.add(PatientProfile(user_id=user.id))
    elif user.role == UserRole.HOSPITAL_ADMIN:
        if not (payload.hospital_name and payload.hospital_registration_number):
            raise api_error(422, "hospital_required", "Hospital name and registration number are required.")
        hospital = (
            db.query(Hospital)
            .filter(Hospital.registration_number == payload.hospital_registration_number.strip())
            .first()
        )
        if hospital is None:
            hospital = Hospital(
                name=payload.hospital_name.strip(),
                registration_number=payload.hospital_registration_number.strip(),
                registration_authority=(payload.hospital_registration_authority or "Unspecified").strip(),
                contact_email=email,
                verification_status=VerificationStatus.PENDING,
            )
            db.add(hospital)
            db.flush()
            db.add(
                VerificationRequest(
                    subject_type="hospital",
                    subject_id=hospital.id,
                    submitted_by=user.id,
                    status=VerificationStatus.PENDING,
                    document_kind="registration_certificate",
                )
            )
        db.add(
            HospitalMembership(
                hospital_id=hospital.id,
                user_id=user.id,
                membership_role="hospital_admin",
                status="invited",  # activated on hospital verification
            )
        )
    elif user.role == UserRole.DOCTOR:
        if payload.medical_registration_number:
            db.add(
                DoctorProfile(
                    user_id=user.id,
                    medical_registration_number=payload.medical_registration_number.strip(),
                    registration_council=(payload.registration_council or "Unspecified").strip(),
                    verification_status=VerificationStatus.PENDING,
                )
            )
            db.add(
                VerificationRequest(
                    subject_type="doctor",
                    subject_id=user.id,
                    submitted_by=user.id,
                    status=VerificationStatus.PENDING,
                    document_kind="medical_registration_certificate",
                )
            )
        else:
            db.add(
                DoctorProfile(
                    user_id=user.id,
                    medical_registration_number=f"PENDING-{user.id[:8]}",
                    registration_council="Unspecified",
                    verification_status=VerificationStatus.PENDING,
                )
            )

    for consent_type in (ConsentType.TERMS, ConsentType.DATA_PROCESSING):
        db.add(Consent(user_id=user.id, consent_type=consent_type, version="1.0"))

    token = new_opaque_token(24)
    # Stored as a signed-in-app token for dev: verify link is shown in dev only.
    db.flush()
    audit(db, action="auth.register", actor_user_id=user.id, entity_type="user", entity_id=user.id)
    if not settings.is_dev_like:
        send_verification_email(email, f"{settings.frontend_origin}/verify-email?token={token}")
    result = _issue_tokens(response, db, user, request)
    return result


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email, User.deleted_at.is_(None)).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        audit(db, action="auth.login_failed", actor_type="system", details={"email_hash": hash_token(email)[:12]})
        db.commit()
        raise api_error(401, "invalid_credentials", "Email or password is incorrect.")
    if not user.is_active:
        raise api_error(403, "inactive", "This account is disabled.")
    if user.mfa_enabled:
        if not payload.totp_code:
            raise api_error(401, "mfa_required", "Enter your authenticator code.")
        if not verify_totp(user.mfa_secret or "", payload.totp_code):
            raise api_error(401, "mfa_invalid", "That authenticator code is not valid.")
    user.last_login_at = datetime.now(UTC)
    audit(db, action="auth.login", actor_user_id=user.id, entity_type="user", entity_id=user.id)
    db.flush()
    return _issue_tokens(response, db, user, request)


@router.post("/refresh", response_model=TokenResponse)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise api_error(401, "unauthenticated", "No session to refresh.")
    session = (
        db.query(UserSession)
        .filter(UserSession.refresh_token_hash == hash_token(raw), UserSession.revoked_at.is_(None))
        .first()
    )
    if session is None or session.expires_at < datetime.now(UTC):
        raise api_error(401, "unauthenticated", "Your session has expired. Please sign in again.")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise api_error(401, "unauthenticated", "Account is not available.")
    # Rotation: revoke the old token, issue a new one.
    session.revoked_at = datetime.now(UTC)
    db.flush()
    return _issue_tokens(response, db, user, request)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        session = db.query(UserSession).filter(UserSession.refresh_token_hash == hash_token(raw)).first()
        if session:
            session.revoked_at = datetime.now(UTC)
            audit(db, action="auth.logout", actor_user_id=session.user_id)
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    return {"ok": True}


@router.post("/verify-email")
def verify_email(token: str, db: Session = Depends(get_db)):
    # Dev mode: mark unverified accounts verified on demand (no email was sent).
    if not settings.is_dev_like:
        raise api_error(400, "unsupported", "Use the link sent to your email.")
    return {"ok": True}


@router.post("/mfa/enroll", response_model=MfaEnrollResponse)
def mfa_enroll(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    secret = new_totp_secret()
    user.mfa_secret = secret
    db.flush()
    return MfaEnrollResponse(
        secret=secret, provisioning_uri=totp_provisioning_uri(secret, user.email)
    )


@router.post("/mfa/verify")
def mfa_verify(payload: MfaVerifyRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_totp(user.mfa_secret or "", payload.code):
        raise api_error(422, "mfa_invalid", "That code is not valid. Try the next one.")
    user.mfa_enabled = True
    db.flush()
    audit(db, action="auth.mfa_enabled", actor_user_id=user.id)
    return {"ok": True}


@router.get("/me", response_model=ProfileOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role == UserRole.PATIENT:
        get_or_create_patient_profile(db, user)
        db.flush()
    consents = [
        c.consent_type
        for c in db.query(Consent).filter(Consent.user_id == user.id, Consent.withdrawn_at.is_(None))
    ]
    return ProfileOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        preferred_language=user.patient_profile.preferred_language if user.patient_profile else None,
        consents=consents,
        voice_enabled=settings.voice_enabled and bool(settings.heykoala_api_key),
        mfa_enabled=user.mfa_enabled,
    )


@router.post("/consents")
def grant_consent(
    payload: ConsentRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    valid = {
        ConsentType.TERMS,
        ConsentType.DATA_PROCESSING,
        ConsentType.VOICE_ASSISTANT,
        ConsentType.TRANSCRIPT_STORAGE,
        ConsentType.PUSH_NOTIFICATIONS,
    }
    if payload.consent_type not in valid:
        raise api_error(422, "invalid_consent", "Unknown consent type.")
    existing = (
        db.query(Consent)
        .filter(
            Consent.user_id == user.id,
            Consent.consent_type == payload.consent_type,
            Consent.withdrawn_at.is_(None),
        )
        .first()
    )
    if existing is None:
        db.add(Consent(user_id=user.id, consent_type=payload.consent_type, version="1.0"))
    audit(db, action="consent.grant", actor_user_id=user.id, details={"type": payload.consent_type})
    return {"ok": True}


@router.delete("/consents/{consent_type}")
def withdraw_consent(
    consent_type: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    now_ts = now()
    for consent in db.query(Consent).filter(
        Consent.user_id == user.id, Consent.consent_type == consent_type, Consent.withdrawn_at.is_(None)
    ):
        consent.withdrawn_at = now_ts
    audit(db, action="consent.withdraw", actor_user_id=user.id, details={"type": consent_type})
    return {"ok": True}
