from __future__ import annotations

import enum


class UserRole(str, enum.Enum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    HOSPITAL_ADMIN = "hospital_admin"
    PLATFORM_ADMIN = "platform_admin"


class VerificationStatus(str, enum.Enum):
    PENDING = "pending"
    UNDER_REVIEW = "under_review"
    VERIFIED = "verified"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class VerificationSubject(str, enum.Enum):
    HOSPITAL = "hospital"
    DOCTOR = "doctor"


class MembershipRole(str, enum.Enum):
    DOCTOR = "doctor"
    HOSPITAL_ADMIN = "hospital_admin"


class MembershipStatus(str, enum.Enum):
    INVITED = "invited"
    ACTIVE = "active"
    REVOKED = "revoked"


class ConsentType(str, enum.Enum):
    TERMS = "terms"
    DATA_PROCESSING = "data_processing"
    VOICE_ASSISTANT = "voice_assistant"
    TRANSCRIPT_STORAGE = "transcript_storage"
    PUSH_NOTIFICATIONS = "push_notifications"


class DocumentStatus(str, enum.Enum):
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


class ExtractionMethod(str, enum.Enum):
    PYMUPDF_TEXT = "pymupdf_text"
    TESSERACT = "tesseract"
    PADDLEOCR = "paddleocr"
    TEXT_INPUT = "text_input"


class PipelineStage(str, enum.Enum):
    TEXT_EXTRACTION = "text_extraction"
    EXTRACTION = "extraction"
    ORGANIZATION = "organization"
    SIMPLIFICATION = "simplification"
    VERIFICATION = "verification"


class JobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AgentName(str, enum.Enum):
    EXTRACTION = "extraction"
    ORGANIZATION = "organization"
    SIMPLIFICATION = "simplification"
    VERIFICATION = "verification"
    PATIENT_ASSISTANCE = "patient_assistance"


class ItemType(str, enum.Enum):
    DIAGNOSIS = "diagnosis"
    SUMMARY = "summary"
    MEDICATION = "medication"
    FOLLOW_UP = "follow_up"
    PRECAUTION = "precaution"
    WARNING_SIGN = "warning_sign"
    DIET = "diet"
    ACTIVITY = "activity"
    OTHER = "other"


class ItemStatus(str, enum.Enum):
    PENDING = "pending"
    VERIFIED = "verified"
    FLAGGED = "flagged"
    CORRECTED = "corrected"
    NOT_APPLICABLE = "not_applicable"


class Urgency(str, enum.Enum):
    ROUTINE = "routine"
    CONTACT_DOCTOR = "contact_doctor"
    EMERGENCY = "emergency"


class FlagType(str, enum.Enum):
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"
    LOW_OCR_CONFIDENCE = "low_ocr_confidence"
    SIMPLIFICATION_DRIFT = "simplification_drift"
    UNSUPPORTED_CLAIM = "unsupported_claim"


class FlagStatus(str, enum.Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class ReviewAction(str, enum.Enum):
    CONFIRM = "confirm"
    CORRECT = "correct"
    NOT_APPLICABLE = "not_applicable"
    APPROVE_DOCUMENT = "approve_document"


class ReminderType(str, enum.Enum):
    MEDICATION = "medication"
    FOLLOW_UP = "follow_up"


class ReminderStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    SENT = "sent"
    ACKNOWLEDGED = "acknowledged"
    CANCELLED = "cancelled"


class VoiceCallStatus(str, enum.Enum):
    REQUESTED = "requested"
    TOKEN_ISSUED = "token_issued"
    CONFIGURED = "configured"
    ACTIVE = "active"
    ENDED = "ended"
    FAILED = "failed"
    REFUSED = "refused"
