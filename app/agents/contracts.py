from __future__ import annotations

from datetime import date, time
from typing import Literal

from pydantic import BaseModel, Field


class SourceSpanContract(BaseModel):
    page_number: int = Field(ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(gt=0)
    quoted_text: str = Field(min_length=1)
    bbox: list[float] | None = None


class RawExtractedItem(BaseModel):
    temp_id: str
    item_type: Literal[
        "diagnosis",
        "summary",
        "medication",
        "follow_up",
        "precaution",
        "warning_sign",
        "diet",
        "activity",
        "other",
    ]
    raw_text: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    source_spans: list[SourceSpanContract] = Field(min_length=1)


class ExtractionOutput(BaseModel):
    discharge_date: date | None = None
    items: list[RawExtractedItem]
    # Items proposed by an LLM whose quote could not be located in the source text.
    # They are discarded (never shown) and reported as a document-level review flag.
    unanchored_count: int = 0


class ScheduleSlotDraft(BaseModel):
    time_of_day: time
    slot_label: str
    mapping_rule: str


class OrganizedMedication(BaseModel):
    temp_id: str
    name: str
    strength: str | None = None
    dose: str | None = None
    route: str | None = None
    frequency_text: str | None = None
    frequency_code: str | None = None
    timing_notes: str | None = None
    with_food: bool | None = None
    duration_text: str | None = None
    duration_days: int | None = None
    schedules: list[ScheduleSlotDraft] = Field(default_factory=list)


class OrganizedFollowUp(BaseModel):
    temp_id: str
    with_whom: str | None = None
    scheduled_date: date | None = None
    scheduled_time: time | None = None
    relative_text: str | None = None
    location: str | None = None
    purpose: str | None = None


class OrganizedInstruction(BaseModel):
    temp_id: str
    category: Literal[
        "diagnosis", "summary", "precaution", "warning_sign", "diet", "activity", "other"
    ]
    urgency: Literal["routine", "contact_doctor", "emergency"] | None = None


class OrganizationOutput(BaseModel):
    medications: list[OrganizedMedication] = Field(default_factory=list)
    follow_ups: list[OrganizedFollowUp] = Field(default_factory=list)
    instructions: list[OrganizedInstruction] = Field(default_factory=list)


class SimplifiedItem(BaseModel):
    temp_id: str
    simplified_text: str = Field(min_length=1)


class SimplificationOutput(BaseModel):
    items: list[SimplifiedItem]


class VerificationFlagDraft(BaseModel):
    temp_id: str | None = None
    flag_type: Literal[
        "missing",
        "ambiguous",
        "conflict",
        "low_ocr_confidence",
        "simplification_drift",
        "unsupported_claim",
    ]
    detail: str


class VerificationOutput(BaseModel):
    verified_temp_ids: list[str]
    flags: list[VerificationFlagDraft]


class PatientAssistanceOutput(BaseModel):
    answer: str
    cited_item_ids: list[str] = Field(default_factory=list)
    refusal_reason: Literal["not_in_document", "medical_advice", "emergency_escalation"] | None = None
