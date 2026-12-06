from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow
from app.db.models.enums import VoiceCallStatus


def _enum(enum_cls: type) -> Enum:
    return Enum(
        enum_cls,
        values_callable=lambda obj: [e.value for e in obj],
        native_enum=False,
        length=40,
    )


class VoiceCall(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "voice_calls"

    patient_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("patient_profiles.id", ondelete="RESTRICT"), nullable=False
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("discharge_documents.id", ondelete="CASCADE"), nullable=False
    )
    started_by: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    participant_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    room_name: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    webhook_secret_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    config_served_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[VoiceCallStatus] = mapped_column(
        _enum(VoiceCallStatus), default=VoiceCallStatus.REQUESTED, nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    events: Mapped[list[VoiceCallEvent]] = relationship(
        back_populates="voice_call", cascade="all, delete-orphan"
    )
    transcripts: Mapped[list[VoiceTranscript]] = relationship(
        back_populates="voice_call", cascade="all, delete-orphan"
    )


class VoiceCallEvent(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "voice_call_events"

    voice_call_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("voice_calls.id", ondelete="CASCADE"), nullable=True
    )
    room_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONType, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    voice_call: Mapped[VoiceCall | None] = relationship(back_populates="events")


class VoiceTranscript(Base, UUIDPrimaryKeyMixin):
    __tablename__ = "voice_transcripts"

    voice_call_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("voice_calls.id", ondelete="CASCADE"), nullable=False
    )
    speaker: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)  # Encrypted PHI
    spoken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    voice_call: Mapped[VoiceCall] = relationship(back_populates="transcripts")
