from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(UTC)


def uuidstr() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON, list: JSON}


class IdMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuidstr)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=now, onupdate=now, nullable=True
    )


# ── Enum values as plain constants (mirror DATABASE_SCHEMA.md §10) ──────
class UserRole:
    PATIENT = "patient"
    DOCTOR = "doctor"
    HOSPITAL_ADMIN = "hospital_admin"
    PLATFORM_ADMIN = "platform_admin"
    ALL = (PATIENT, DOCTOR, HOSPITAL_ADMIN, PLATFORM_ADMIN)


class VerificationStatus:
    PENDING = "pending"
    UNDER_REVIEW = "under_review"
    VERIFIED = "verified"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class DocumentStatus:
    UPLOADED = "uploaded"
    EXTRACTING_TEXT = "extracting_text"
    EXTRACTING = "extracting"
    ORGANIZING = "organizing"
    SIMPLIFYING = "simplifying"
    VERIFYING = "verifying"
    NEEDS_REVIEW = "needs_review"
    VERIFIED = "verified"
    PUBLISHED = "published"
    FAILED = "failed"
    REJECTED = "rejected"
    ARCHIVED = "archived"
    PROCESSING = (EXTRACTING_TEXT, EXTRACTING, ORGANIZING, SIMPLIFYING, VERIFYING)


class ItemType:
    DIAGNOSIS = "diagnosis"
    SUMMARY = "summary"
    MEDICATION = "medication"
    FOLLOW_UP = "follow_up"
    PRECAUTION = "precaution"
    WARNING_SIGN = "warning_sign"
    DIET = "diet"
    ACTIVITY = "activity"
    OTHER = "other"
    ALL = (DIAGNOSIS, SUMMARY, MEDICATION, FOLLOW_UP, PRECAUTION, WARNING_SIGN, DIET, ACTIVITY, OTHER)


class ItemStatus:
    PENDING = "pending"
    VERIFIED = "verified"
    FLAGGED = "flagged"
    CORRECTED = "corrected"
    NOT_APPLICABLE = "not_applicable"


class FlagType:
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"
    LOW_OCR_CONFIDENCE = "low_ocr_confidence"
    SIMPLIFICATION_DRIFT = "simplification_drift"
    UNSUPPORTED_CLAIM = "unsupported_claim"


class FlagStatus:
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class PipelineStage:
    TEXT_EXTRACTION = "text_extraction"
    EXTRACTION = "extraction"
    ORGANIZATION = "organization"
    SIMPLIFICATION = "simplification"
    VERIFICATION = "verification"
    ORDER = (TEXT_EXTRACTION, EXTRACTION, ORGANIZATION, SIMPLIFICATION, VERIFICATION)


class JobStatus:
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AgentName:
    EXTRACTION = "extraction"
    ORGANIZATION = "organization"
    SIMPLIFICATION = "simplification"
    VERIFICATION = "verification"
    PATIENT_ASSISTANCE = "patient_assistance"


class ReviewAction:
    CONFIRM = "confirm"
    CORRECT = "correct"
    NOT_APPLICABLE = "not_applicable"
    APPROVE_DOCUMENT = "approve_document"


class VoiceCallStatus:
    REQUESTED = "requested"
    TOKEN_ISSUED = "token_issued"
    CONFIGURED = "configured"
    ACTIVE = "active"
    ENDED = "ended"
    FAILED = "failed"
    REFUSED = "refused"


class ConsentType:
    TERMS = "terms"
    DATA_PROCESSING = "data_processing"
    VOICE_ASSISTANT = "voice_assistant"
    TRANSCRIPT_STORAGE = "transcript_storage"
    PUSH_NOTIFICATIONS = "push_notifications"
