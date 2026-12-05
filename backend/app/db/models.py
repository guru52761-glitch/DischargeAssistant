"""SQLAlchemy models for all domains (see DATABASE_SCHEMA.md)."""

from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin  # noqa: I001


# ── Identity ────────────────────────────────────────────────────────────
class User(Base, IdMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(255))
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(32), default="patient", index=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    mfa_secret: Mapped[str | None] = mapped_column(String(64))
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    patient_profile: Mapped[PatientProfile | None] = relationship(
        back_populates="user", uselist=False
    )
    doctor_profile: Mapped[DoctorProfile | None] = relationship(
        back_populates="user", uselist=False
    )


class Session(Base, IdMixin):
    __tablename__ = "sessions"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_agent: Mapped[str | None] = mapped_column(String(300))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replaced_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class Consent(Base, IdMixin):
    __tablename__ = "consents"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    consent_type: Mapped[str] = mapped_column(String(40))
    version: Mapped[str] = mapped_column(String(20), default="1.0")
    granted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ── Hospitals / doctors / verification ──────────────────────────────────
class Hospital(Base, IdMixin, TimestampMixin):
    __tablename__ = "hospitals"

    name: Mapped[str] = mapped_column(String(200))
    registration_number: Mapped[str] = mapped_column(String(100), unique=True)
    registration_authority: Mapped[str] = mapped_column(String(200))
    address_line: Mapped[str | None] = mapped_column(String(300))
    city: Mapped[str | None] = mapped_column(String(100))
    state: Mapped[str | None] = mapped_column(String(100))
    postal_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str] = mapped_column(String(100), default="India")
    contact_email: Mapped[str] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(String(36))
    requires_doctor_signoff: Mapped[bool] = mapped_column(Boolean, default=True)


class HospitalMembership(Base, IdMixin, TimestampMixin):
    __tablename__ = "hospital_memberships"
    __table_args__ = (UniqueConstraint("hospital_id", "user_id", name="uq_membership_hospital_user"),)

    hospital_id: Mapped[str] = mapped_column(ForeignKey("hospitals.id"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    membership_role: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="invited")
    invited_by: Mapped[str | None] = mapped_column(String(36))
    attested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attested_by: Mapped[str | None] = mapped_column(String(36))


class DoctorProfile(Base, TimestampMixin):
    __tablename__ = "doctor_profiles"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    medical_registration_number: Mapped[str] = mapped_column(String(100), unique=True)
    registration_council: Mapped[str] = mapped_column(String(200))
    registration_year: Mapped[int | None] = mapped_column(Integer)
    specialization: Mapped[str | None] = mapped_column(String(200))
    verification_status: Mapped[str] = mapped_column(String(32), default="pending")
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(String(36))

    user: Mapped[User] = relationship(back_populates="doctor_profile")


class VerificationRequest(Base, IdMixin, TimestampMixin):
    __tablename__ = "verification_requests"

    subject_type: Mapped[str] = mapped_column(String(20))
    subject_id: Mapped[str] = mapped_column(String(36), index=True)
    submitted_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    reviewer_id: Mapped[str | None] = mapped_column(String(36))
    decision_reason: Mapped[str | None] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    document_kind: Mapped[str | None] = mapped_column(String(80))
    document_filename: Mapped[str | None] = mapped_column(String(300))
    document_storage_key: Mapped[str | None] = mapped_column(String(400))


# ── Patients & documents ────────────────────────────────────────────────
class PatientProfile(Base, IdMixin, TimestampMixin):
    __tablename__ = "patient_profiles"

    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), unique=True)
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    preferred_language: Mapped[str] = mapped_column(String(20), default="en-IN")
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")

    user: Mapped[User | None] = relationship(back_populates="patient_profile")


class DischargeDocument(Base, IdMixin, TimestampMixin):
    __tablename__ = "discharge_documents"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    hospital_id: Mapped[str | None] = mapped_column(ForeignKey("hospitals.id"), index=True)
    uploaded_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    original_filename: Mapped[str] = mapped_column(String(300))
    storage_key: Mapped[str] = mapped_column(String(400))
    mime_type: Mapped[str] = mapped_column(String(100))
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    page_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="uploaded", index=True)
    status_reason: Mapped[str | None] = mapped_column(Text)
    discharge_date: Mapped[date | None] = mapped_column(Date)
    summary_title: Mapped[str | None] = mapped_column(String(300))
    approved_by: Mapped[str | None] = mapped_column(String(36))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    patient: Mapped[PatientProfile] = relationship()
    pages: Mapped[list[DocumentPage]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="DocumentPage.page_number"
    )
    items: Mapped[list[ExtractedItem]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )


class DocumentPage(Base, IdMixin):
    __tablename__ = "document_pages"
    __table_args__ = (UniqueConstraint("document_id", "page_number", name="uq_page_doc_number"),)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("discharge_documents.id", ondelete="CASCADE"), index=True
    )
    page_number: Mapped[int] = mapped_column(Integer)
    extraction_method: Mapped[str] = mapped_column(String(30), default="pymupdf_text")
    text: Mapped[str] = mapped_column(Text, default="")
    words: Mapped[list] = mapped_column(JSON, default=list)
    mean_confidence: Mapped[float | None] = mapped_column(Float)
    image_storage_key: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    document: Mapped[DischargeDocument] = relationship(back_populates="pages")


# ── Pipeline ────────────────────────────────────────────────────────────
class PipelineJob(Base, IdMixin):
    __tablename__ = "pipeline_jobs"

    document_id: Mapped[str] = mapped_column(
        ForeignKey("discharge_documents.id", ondelete="CASCADE"), index=True
    )
    stage: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(100))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRun(Base, IdMixin):
    __tablename__ = "agent_runs"

    document_id: Mapped[str] = mapped_column(ForeignKey("discharge_documents.id"), index=True)
    agent: Mapped[str] = mapped_column(String(40))
    model_provider: Mapped[str] = mapped_column(String(60), default="mock")
    model_id: Mapped[str] = mapped_column(String(120), default="mock")
    prompt_version: Mapped[str] = mapped_column(String(20), default="v1")
    input_sha256: Mapped[str] = mapped_column(String(64), default="")
    output: Mapped[dict] = mapped_column(JSON, default=dict)
    token_usage: Mapped[dict | None] = mapped_column(JSON)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="succeeded")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


# ── Extracted content ───────────────────────────────────────────────────
class ExtractedItem(Base, IdMixin):
    __tablename__ = "extracted_items"

    document_id: Mapped[str] = mapped_column(
        ForeignKey("discharge_documents.id", ondelete="CASCADE"), index=True
    )
    item_type: Mapped[str] = mapped_column(String(30), index=True)
    raw_text: Mapped[str] = mapped_column(Text, default="")
    simplified_text: Mapped[str | None] = mapped_column(Text)
    corrected_text: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    display_order: Mapped[int] = mapped_column(Integer, default=0)
    created_by_run: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)

    document: Mapped[DischargeDocument] = relationship(back_populates="items")
    spans: Mapped[list[SourceSpan]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )
    medication: Mapped[Medication | None] = relationship(
        back_populates="item", uselist=False, cascade="all, delete-orphan"
    )
    follow_up: Mapped[FollowUp | None] = relationship(
        back_populates="item", uselist=False, cascade="all, delete-orphan"
    )
    instruction: Mapped[Instruction | None] = relationship(
        back_populates="item", uselist=False, cascade="all, delete-orphan"
    )
    flags: Mapped[list[ReviewFlag]] = relationship(back_populates="item")

    @property
    def effective_text(self) -> str:
        return self.corrected_text or self.simplified_text or self.raw_text

    @property
    def is_patient_visible(self) -> bool:
        return self.status in {"verified", "corrected"} and bool(
            self.corrected_text or self.simplified_text or self.raw_text
        )


class SourceSpan(Base, IdMixin):
    __tablename__ = "source_spans"

    item_id: Mapped[str] = mapped_column(
        ForeignKey("extracted_items.id", ondelete="CASCADE"), index=True
    )
    page_id: Mapped[str] = mapped_column(ForeignKey("document_pages.id"), index=True)
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    quoted_text: Mapped[str] = mapped_column(Text, default="")

    item: Mapped[ExtractedItem] = relationship(back_populates="spans")


class Medication(Base, IdMixin):
    __tablename__ = "medications"

    item_id: Mapped[str] = mapped_column(
        ForeignKey("extracted_items.id", ondelete="CASCADE"), unique=True
    )
    name: Mapped[str] = mapped_column(String(200))
    strength: Mapped[str | None] = mapped_column(String(80))
    dose: Mapped[str | None] = mapped_column(String(80))
    route: Mapped[str | None] = mapped_column(String(40))
    frequency_text: Mapped[str | None] = mapped_column(String(80))
    frequency_code: Mapped[str | None] = mapped_column(String(40))
    timing_notes: Mapped[str | None] = mapped_column(String(200))
    with_food: Mapped[bool | None] = mapped_column(Boolean)
    duration_text: Mapped[str | None] = mapped_column(String(80))
    duration_days: Mapped[int | None] = mapped_column(Integer)
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)

    item: Mapped[ExtractedItem] = relationship(back_populates="medication")
    schedules: Mapped[list[MedicationSchedule]] = relationship(
        back_populates="medication", cascade="all, delete-orphan"
    )


class MedicationSchedule(Base, IdMixin):
    __tablename__ = "medication_schedules"

    medication_item_id: Mapped[str] = mapped_column(
        ForeignKey("medications.item_id", ondelete="CASCADE"), index=True
    )
    time_of_day: Mapped[time] = mapped_column(Time)
    slot_label: Mapped[str] = mapped_column(String(20))
    mapping_rule: Mapped[str] = mapped_column(String(120))
    patient_adjusted: Mapped[bool] = mapped_column(Boolean, default=False)

    medication: Mapped[Medication] = relationship(back_populates="schedules")


class FollowUp(Base, IdMixin):
    __tablename__ = "follow_ups"

    item_id: Mapped[str] = mapped_column(
        ForeignKey("extracted_items.id", ondelete="CASCADE"), unique=True
    )
    with_whom: Mapped[str | None] = mapped_column(String(200))
    scheduled_date: Mapped[date | None] = mapped_column(Date)
    scheduled_time: Mapped[time | None] = mapped_column(Time)
    relative_text: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(200))
    purpose: Mapped[str | None] = mapped_column(String(300))

    item: Mapped[ExtractedItem] = relationship(back_populates="follow_up")


class Instruction(Base, IdMixin):
    __tablename__ = "instructions"

    item_id: Mapped[str] = mapped_column(
        ForeignKey("extracted_items.id", ondelete="CASCADE"), unique=True
    )
    category: Mapped[str] = mapped_column(String(30))
    urgency: Mapped[str | None] = mapped_column(String(20))

    item: Mapped[ExtractedItem] = relationship(back_populates="instruction")


# ── Verification & review ───────────────────────────────────────────────
class ReviewFlag(Base, IdMixin):
    __tablename__ = "review_flags"

    item_id: Mapped[str | None] = mapped_column(
        ForeignKey("extracted_items.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[str] = mapped_column(ForeignKey("discharge_documents.id"), index=True)
    flag_type: Mapped[str] = mapped_column(String(40), index=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    raised_by: Mapped[str] = mapped_column(String(40), default="verification")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    item: Mapped[ExtractedItem | None] = relationship(back_populates="flags")


class Review(Base, IdMixin):
    __tablename__ = "reviews"

    flag_id: Mapped[str | None] = mapped_column(String(36))
    item_id: Mapped[str | None] = mapped_column(String(36))
    document_id: Mapped[str] = mapped_column(String(36), index=True)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(30))
    previous_value: Mapped[dict | None] = mapped_column(JSON)
    new_value: Mapped[dict | None] = mapped_column(JSON)
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


# ── Engagement ──────────────────────────────────────────────────────────
class Reminder(Base, IdMixin):
    __tablename__ = "reminders"

    document_id: Mapped[str] = mapped_column(ForeignKey("discharge_documents.id"), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    reminder_type: Mapped[str] = mapped_column(String(20))
    source_item_id: Mapped[str | None] = mapped_column(String(36))
    title: Mapped[str] = mapped_column(String(200), default="")
    body: Mapped[str] = mapped_column(String(300), default="")
    fire_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    recurrence: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="scheduled", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class PushSubscription(Base, IdMixin):
    __tablename__ = "push_subscriptions"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    p256dh: Mapped[str] = mapped_column(Text)
    auth: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChatMessage(Base, IdMixin):
    __tablename__ = "chat_messages"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("discharge_documents.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    cited_item_ids: Mapped[list | None] = mapped_column(JSON)
    refusal_reason: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


# ── Voice ───────────────────────────────────────────────────────────────
class VoiceCall(Base, IdMixin):
    __tablename__ = "voice_calls"

    patient_id: Mapped[str] = mapped_column(ForeignKey("patient_profiles.id"), index=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("discharge_documents.id"))
    started_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    participant_identity: Mapped[str] = mapped_column(String(100))
    room_name: Mapped[str | None] = mapped_column(String(120), unique=True)
    agent_name: Mapped[str | None] = mapped_column(String(120))
    webhook_secret_hash: Mapped[str] = mapped_column(String(64))
    webhook_secret_secret: Mapped[str | None] = mapped_column(Text)
    tool_token_hash: Mapped[str] = mapped_column(String(64))
    tool_token_secret: Mapped[str | None] = mapped_column(Text)
    tool_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    config_served_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="requested", index=True)
    last_event: Mapped[str | None] = mapped_column(String(60))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class VoiceCallEvent(Base, IdMixin):
    __tablename__ = "voice_call_events"

    voice_call_id: Mapped[str | None] = mapped_column(String(36), index=True)
    room_name: Mapped[str | None] = mapped_column(String(120), index=True)
    event_type: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


class VoiceTranscript(Base, IdMixin):
    __tablename__ = "voice_transcripts"

    voice_call_id: Mapped[str] = mapped_column(ForeignKey("voice_calls.id", ondelete="CASCADE"))
    speaker: Mapped[str] = mapped_column(String(40))
    text: Mapped[str] = mapped_column(Text)
    spoken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)


# ── Audit ───────────────────────────────────────────────────────────────
class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), index=True)
    actor_type: Mapped[str] = mapped_column(String(30), default="user")
    action: Mapped[str] = mapped_column(String(80), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(60), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), index=True)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=datetime.utcnow)
