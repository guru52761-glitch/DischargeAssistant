"""Pydantic request/response models (grouped by domain in one module for size)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, EmailStr, Field


# ── Auth ────────────────────────────────────────────────────────────────
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    full_name: str = Field(min_length=2, max_length=120)
    role: str = "patient"
    hospital_name: str | None = None
    hospital_registration_number: str | None = None
    hospital_registration_authority: str | None = None
    medical_registration_number: str | None = None
    registration_council: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    totp_code: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class UserOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    email_verified: bool
    mfa_enabled: bool = False
    first_name: str = ""


class MfaEnrollResponse(BaseModel):
    secret: str
    provisioning_uri: str


class MfaVerifyRequest(BaseModel):
    code: str


class ConsentRequest(BaseModel):
    consent_type: str


# ── Documents ───────────────────────────────────────────────────────────
class DocumentOut(BaseModel):
    id: str
    filename: str
    mime_type: str
    status: str
    status_reason: str | None = None
    page_count: int | None = None
    created_at: str | None = None
    published_at: str | None = None
    hospital: str | None = None
    open_flags: int = 0


class SourceSpanOut(BaseModel):
    page_number: int | None
    char_start: int
    char_end: int
    quoted_text: str


class ItemOut(BaseModel):
    id: str
    type: str
    text: str
    raw_text: str | None = None
    simplified_text: str | None = None
    status: str
    confidence: float = 1.0
    urgency: str | None = None
    source: SourceSpanOut | None = None
    medication: dict[str, Any] | None = None
    follow_up: dict[str, Any] | None = None
    flags: list[dict[str, Any]] = Field(default_factory=list)


class PlanOut(BaseModel):
    document: dict[str, Any]
    warning_signs: list[ItemOut]
    today_schedule: list[dict[str, Any]]
    medications: list[ItemOut]
    follow_ups: list[ItemOut]
    precautions: list[ItemOut]
    diet: list[ItemOut]
    activity: list[ItemOut]
    summary: list[ItemOut]
    unclear: list[dict[str, Any]]
    open_flags: list[dict[str, Any]]
    disclaimer: str


class DocumentStatusOut(BaseModel):
    id: str
    status: str
    status_reason: str | None = None
    page_count: int | None = None
    open_flags: int = 0
    item_count: int = 0
    verified_count: int = 0


# ── Review ──────────────────────────────────────────────────────────────
class FlagOut(BaseModel):
    id: str
    document_id: str
    item_id: str | None
    flag_type: str
    detail: str
    status: str
    item_text: str | None = None
    item_type: str | None = None
    source: SourceSpanOut | None = None
    page_preview: str | None = None


class ReviewQueueOut(BaseModel):
    flags: list[FlagOut]
    document_id: str
    document: DocumentOut


class ResolveFlagRequest(BaseModel):
    action: str  # confirm | correct | not_applicable
    corrected_text: str | None = None
    corrected_fields: dict[str, str | None] | None = None
    comment: str | None = None


class PageImageOut(BaseModel):
    page_number: int
    extraction_method: str
    mean_confidence: float | None
    text: str
    words: list[dict[str, Any]]
    image_data_url: str | None


# ── Chat ────────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class CitationOut(BaseModel):
    item_id: str
    label: str


class ChatResponse(BaseModel):
    answer: str
    cited_item_ids: list[str]
    citations: list[CitationOut]
    refusal_reason: str | None = None
    escalation: bool = False
    disclaimer: str


class ChatMessageOut(BaseModel):
    id: str
    role: str
    content: str
    cited_item_ids: list[str] | None = None
    refusal_reason: str | None = None
    created_at: str | None = None


# ── Voice ───────────────────────────────────────────────────────────────
class StartCallRequest(BaseModel):
    document_id: str


class StartCallResponse(BaseModel):
    voice_call_id: str
    token: str
    room_name: str | None = None
    agent_name: str | None = None
    stt: dict[str, Any] | None = None
    llm: dict[str, Any] | None = None
    tts: dict[str, Any] | None = None


class TranscriptMessage(BaseModel):
    speaker: str
    text: str


# ── Hospital / admin ────────────────────────────────────────────────────
class HospitalOut(BaseModel):
    id: str
    name: str
    city: str | None
    verification_status: str
    requires_doctor_signoff: bool
    registration_number: str
    registration_authority: str


class HospitalRegisterRequest(BaseModel):
    name: str
    registration_number: str
    registration_authority: str
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    contact_email: EmailStr
    contact_phone: str | None = None


class VerificationDecisionRequest(BaseModel):
    decision: str  # verified | rejected
    reason: str | None = None


class VerificationQueueItem(BaseModel):
    id: str
    subject_type: str
    subject_id: str
    subject_name: str
    status: str
    submitted_at: str | None
    details: dict[str, Any]


class DoctorVerificationSubmit(BaseModel):
    medical_registration_number: str
    registration_council: str
    registration_year: int | None = None
    specialization: str | None = None
    hospital_id: str | None = None


# ── Dashboard extras ────────────────────────────────────────────────────
class ReminderOut(BaseModel):
    id: str
    reminder_type: str
    title: str
    body: str
    fire_at: str
    status: str
    source_item_id: str | None = None


class ImpactOut(BaseModel):
    total_items: int
    verified_items: int
    traceable_items: int
    open_flags: int
    jargon_terms: list[str]
    jargon_count: int
    medication: dict[str, Any]
    simplification_coverage: int


class PushSubscriptionIn(BaseModel):
    endpoint: str
    keys: dict[str, str]


class ProfileOut(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    preferred_language: str | None = None
    consents: list[str] = Field(default_factory=list)
    voice_enabled: bool = False
    mfa_enabled: bool = False


class HealthOut(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
    ts: str | None = None


class DemoAccount(BaseModel):
    role: str
    email: str
    name: str
    password: str


class DemoAccountsOut(BaseModel):
    accounts: list[DemoAccount]
    sample_document_status: str | None = None


TokenResponse.model_rebuild()
