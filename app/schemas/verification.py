from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.db.models.enums import VerificationStatus, VerificationSubject


class HospitalCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    registration_number: str = Field(min_length=2, max_length=128)
    registration_authority: str = Field(min_length=2, max_length=255)
    address_line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None
    country: str = "India"
    contact_email: EmailStr
    contact_phone: str | None = None
    requires_doctor_signoff: bool = True


class HospitalResponse(BaseModel):
    id: uuid.UUID
    name: str
    registration_number: str
    registration_authority: str
    city: str | None
    state: str | None
    verification_status: VerificationStatus
    requires_doctor_signoff: bool
    verified_at: datetime | None


class DoctorInviteRequest(BaseModel):
    email: EmailStr


class DoctorVerificationSubmitRequest(BaseModel):
    medical_registration_number: str = Field(min_length=2, max_length=128)
    registration_council: str = Field(min_length=2, max_length=255)
    registration_year: int | None = None
    specialization: str | None = None


class VerificationDecisionRequest(BaseModel):
    status: VerificationStatus
    decision_reason: str | None = None


class VerificationRequestResponse(BaseModel):
    id: uuid.UUID
    subject_type: VerificationSubject
    subject_id: uuid.UUID
    status: VerificationStatus
    decision_reason: str | None
    submitted_at: datetime
    decided_at: datetime | None
