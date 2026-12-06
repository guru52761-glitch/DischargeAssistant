from __future__ import annotations

import uuid
from datetime import date, datetime, time

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import (
    AgentName,
    FlagStatus,
    FlagType,
    ItemStatus,
    ItemType,
    JobStatus,
    PipelineStage,
    ReviewAction,
    Urgency,
)


def _enum(enum_cls: type) -> Enum:
    return Enum(
        enum_cls,
        values_callable=lambda obj: [e.value for e in obj],
        native_enum=False,
        length=40,
    )


class PipelineJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "pipeline_jobs"
    __table_args__ = (Index("ix_pipeline_jobs_status_run_after", "status", "run_after"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discharge_documents.id", ondelete="CASCADE"), nullable=False
    )
    stage: Mapped[PipelineStage] = mapped_column(_enum(PipelineStage), nullable=False)
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus), default=JobStatus.QUEUED, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class AgentRun(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "agent_runs"

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discharge_documents.id", ondelete="CASCADE"), nullable=False
    )
    agent: Mapped[AgentName] = mapped_column(_enum(AgentName), nullable=False)
    model_provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    input_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    output: Mapped[dict] = mapped_column(JSONType, nullable=False)
    token_usage: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[JobStatus] = mapped_column(_enum(JobStatus), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ExtractedItem(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "extracted_items"
    __table_args__ = (
        Index("ix_extracted_items_doc_type_status", "document_id", "item_type", "status"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discharge_documents.id", ondelete="CASCADE"), nullable=False
    )
    item_type: Mapped[ItemType] = mapped_column(_enum(ItemType), nullable=False)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)  # Encrypted PHI
    simplified_text: Mapped[str | None] = mapped_column(Text, nullable=True)  # Encrypted PHI
    corrected_text: Mapped[str | None] = mapped_column(Text, nullable=True)  # Encrypted PHI
    confidence: Mapped[float | None] = mapped_column(Numeric(4, 3), nullable=True)
    status: Mapped[ItemStatus] = mapped_column(
        _enum(ItemStatus), default=ItemStatus.PENDING, nullable=False
    )
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by_run: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("agent_runs.id"), nullable=True
    )

    source_spans: Mapped[list[SourceSpan]] = relationship(
        back_populates="item", cascade="all, delete-orphan"
    )
    medication: Mapped[Medication | None] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )
    follow_up: Mapped[FollowUp | None] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )
    instruction: Mapped[Instruction | None] = relationship(
        back_populates="item", cascade="all, delete-orphan", uselist=False
    )


class SourceSpan(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "source_spans"
    __table_args__ = (CheckConstraint("char_end > char_start", name="ck_span_offsets"),)

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False
    )
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)
    bbox: Mapped[list[float] | None] = mapped_column(JSONType, nullable=True)
    quoted_text: Mapped[str] = mapped_column(Text, nullable=False)  # Encrypted PHI
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    item: Mapped[ExtractedItem] = relationship(back_populates="source_spans")


class Medication(Base):
    __tablename__ = "medications"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id", ondelete="CASCADE"), primary_key=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)  # Encrypted PHI
    strength: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dose: Mapped[str | None] = mapped_column(String(128), nullable=True)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    frequency_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    timing_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    with_food: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    duration_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    duration_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)

    item: Mapped[ExtractedItem] = relationship(back_populates="medication")
    schedules: Mapped[list[MedicationSchedule]] = relationship(
        back_populates="medication", cascade="all, delete-orphan"
    )


class MedicationSchedule(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "medication_schedules"

    medication_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("medications.item_id", ondelete="CASCADE"), nullable=False
    )
    time_of_day: Mapped[time] = mapped_column(Time, nullable=False)
    slot_label: Mapped[str] = mapped_column(String(32), nullable=False)
    mapping_rule: Mapped[str] = mapped_column(String(128), nullable=False)
    patient_adjusted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    medication: Mapped[Medication] = relationship(back_populates="schedules")


class FollowUp(Base):
    __tablename__ = "follow_ups"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id", ondelete="CASCADE"), primary_key=True
    )
    with_whom: Mapped[str | None] = mapped_column(Text, nullable=True)  # Encrypted PHI
    scheduled_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    scheduled_time: Mapped[time | None] = mapped_column(Time, nullable=True)
    relative_text: Mapped[str | None] = mapped_column(String(128), nullable=True)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)  # Encrypted PHI

    item: Mapped[ExtractedItem] = relationship(back_populates="follow_up")


class Instruction(Base):
    __tablename__ = "instructions"

    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id", ondelete="CASCADE"), primary_key=True
    )
    category: Mapped[ItemType] = mapped_column(_enum(ItemType), nullable=False)
    urgency: Mapped[Urgency | None] = mapped_column(_enum(Urgency), nullable=True)

    item: Mapped[ExtractedItem] = relationship(back_populates="instruction")


class ReviewFlag(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "review_flags"
    __table_args__ = (Index("ix_review_flags_doc_status", "document_id", "status"),)

    item_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id", ondelete="CASCADE"), nullable=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discharge_documents.id", ondelete="CASCADE"), nullable=False
    )
    flag_type: Mapped[FlagType] = mapped_column(_enum(FlagType), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    raised_by: Mapped[AgentName] = mapped_column(_enum(AgentName), nullable=False)
    status: Mapped[FlagStatus] = mapped_column(_enum(FlagStatus), default=FlagStatus.OPEN, nullable=False)


class Review(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "reviews"

    flag_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("review_flags.id"), nullable=True
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("extracted_items.id"), nullable=False
    )
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    action: Mapped[ReviewAction] = mapped_column(_enum(ReviewAction), nullable=False)
    previous_value: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    new_value: Mapped[dict | None] = mapped_column(JSONType, nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)  # Encrypted PHI
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
