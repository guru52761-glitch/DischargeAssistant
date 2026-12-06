from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel

from app.db.models.enums import DocumentStatus, ItemStatus, ItemType


class DocumentSummaryResponse(BaseModel):
    id: uuid.UUID
    patient_id: uuid.UUID
    hospital_id: uuid.UUID | None
    mime_type: str
    page_count: int | None
    status: DocumentStatus
    status_reason: str | None
    discharge_date: date | None
    created_at: datetime
    published_at: datetime | None


class DocumentStatusResponse(BaseModel):
    id: uuid.UUID
    status: DocumentStatus
    status_reason: str | None
    page_count: int | None


class SourceSpanResponse(BaseModel):
    page_number: int
    char_start: int
    char_end: int
    bbox: list[float] | None
    quoted_text: str


class ExtractedItemResponse(BaseModel):
    id: uuid.UUID
    item_type: ItemType
    raw_text: str
    simplified_text: str | None
    corrected_text: str | None
    confidence: float | None
    status: ItemStatus
    source_spans: list[SourceSpanResponse]
