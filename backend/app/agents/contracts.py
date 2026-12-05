"""Typed contracts between agents (ARCHITECTURE.md §4.1). Each agent reads and
writes schema-validated JSON; an agent can only add data or raise flags."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SpanRef(BaseModel):
    page_number: int = Field(ge=1)
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    quoted_text: str = ""


class RawItem(BaseModel):
    """Extraction Agent output unit."""

    item_type: str
    raw_text: str
    source_spans: list[SpanRef] = Field(default_factory=list)
    confidence: float = Field(default=0.9, ge=0, le=1)
    # Raw, verbatim medication fields as they appear (may be partial).
    fields: dict[str, str | None] = Field(default_factory=dict)


class ExtractionOutput(BaseModel):
    items: list[RawItem] = Field(default_factory=list)


class OrganizedMedication(BaseModel):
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
    # time slot -> (HH:MM, mapping rule name)
    schedule: list[ScheduleSlot] = Field(default_factory=list)


class ScheduleSlot(BaseModel):
    slot_label: str
    time_of_day: str  # "08:00"
    mapping_rule: str


class OrganizedFollowUp(BaseModel):
    with_whom: str | None = None
    scheduled_date: str | None = None  # ISO date
    relative_text: str | None = None
    location: str | None = None
    purpose: str | None = None


class OrganizedInstruction(BaseModel):
    category: str
    urgency: str | None = None


class OrganizedItem(BaseModel):
    item_id: str
    item_type: str
    medication: OrganizedMedication | None = None
    follow_up: OrganizedFollowUp | None = None
    instruction: OrganizedInstruction | None = None


class OrganizationOutput(BaseModel):
    items: list[OrganizedItem] = Field(default_factory=list)


class SimplifiedItem(BaseModel):
    item_id: str
    simplified_text: str


class SimplificationOutput(BaseModel):
    items: list[SimplifiedItem] = Field(default_factory=list)


class VerificationFinding(BaseModel):
    item_id: str | None = None
    flag_type: str
    detail: str


class VerificationOutput(BaseModel):
    findings: list[VerificationFinding] = Field(default_factory=list)


class AssistantAnswer(BaseModel):
    answer: str
    cited_item_ids: list[str] = Field(default_factory=list)
    refusal_reason: str | None = None  # not_in_document | medical_advice | emergency_escalation
    escalation: bool = False


# Canonical minimal test document used by the mock LLM to exercise the pipeline.
SAMPLE_ITEM_TYPES = [
    "diagnosis",
    "summary",
    "medication",
    "follow_up",
    "precaution",
    "warning_sign",
    "diet",
    "activity",
]
