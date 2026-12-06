from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.base import LLMClient
from app.agents.patient_assistance import run_patient_assistance_agent
from app.api.deps import require_role
from app.core.encryption import get_encryptor, safe_decrypt_text
from app.core.permissions import assert_can_view_document
from app.db.models.documents import DischargeDocument
from app.db.models.engagement import ChatMessage
from app.db.models.enums import DocumentStatus, ItemStatus, UserRole
from app.db.models.identity import PatientProfile, User
from app.db.models.pipeline import ExtractedItem
from app.db.session import get_db
from app.services.plan_builder import DISCLAIMER

router = APIRouter(tags=["chat"])

READY = {DocumentStatus.PUBLISHED, DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class Citation(BaseModel):
    id: str
    item_type: str
    text: str


class ChatResponse(BaseModel):
    answer: str
    cited_item_ids: list[str]
    citations: list[Citation] = []
    refusal_reason: str | None
    engine: str = "rules"
    disclaimer: str = DISCLAIMER


def _item_text(it: ExtractedItem) -> str:
    if it.corrected_text:
        return safe_decrypt_text(it.corrected_text)
    return safe_decrypt_text(it.simplified_text) or safe_decrypt_text(it.raw_text)


@router.post("/documents/{document_id}/chat", response_model=ChatResponse)
def chat_with_document(
    document_id: uuid.UUID,
    body: ChatRequest,
    user: User = Depends(require_role(UserRole.PATIENT)),
    db: Session = Depends(get_db),
) -> ChatResponse:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_view_document(db, user, doc)
    if doc.status not in READY:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your recovery plan is not ready yet. Please wait until processing finishes.",
        )
    profile = db.scalar(select(PatientProfile).where(PatientProfile.user_id == user.id))
    if not profile:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Patient profile required")

    # Only verified (or doctor-corrected) items are ever given to the assistant.
    items = db.scalars(
        select(ExtractedItem).where(
            ExtractedItem.document_id == doc.id,
            ExtractedItem.status.in_([ItemStatus.VERIFIED, ItemStatus.CORRECTED]),
        )
    ).all()
    verified_items = [{"id": str(it.id), "item_type": it.item_type.value, "text": _item_text(it)} for it in items]
    by_id = {v["id"]: v for v in verified_items}

    client = LLMClient()
    result, _ = run_patient_assistance_agent(body.message, verified_items, llm=client)

    enc = get_encryptor()
    db.add(ChatMessage(patient_id=profile.id, document_id=doc.id, role="user",
                       content=enc.encrypt_text(body.message) or "", cited_item_ids=[]))
    db.add(ChatMessage(patient_id=profile.id, document_id=doc.id, role="assistant",
                       content=enc.encrypt_text(result.answer) or "", cited_item_ids=result.cited_item_ids,
                       refusal_reason=result.refusal_reason))
    db.commit()

    return ChatResponse(
        answer=result.answer,
        cited_item_ids=result.cited_item_ids,
        citations=[Citation(**by_id[cid]) for cid in result.cited_item_ids if cid in by_id],
        refusal_reason=result.refusal_reason,
        engine=client.last_engine,
    )


@router.get("/documents/{document_id}/chat")
def chat_history(
    document_id: uuid.UUID,
    user: User = Depends(require_role(UserRole.PATIENT)),
    db: Session = Depends(get_db),
) -> list[dict]:
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    assert_can_view_document(db, user, doc)
    msgs = db.scalars(
        select(ChatMessage).where(ChatMessage.document_id == doc.id).order_by(ChatMessage.created_at.asc())
    ).all()
    return [
        {
            "id": str(m.id),
            "role": m.role,
            "content": safe_decrypt_text(m.content),
            "cited_item_ids": m.cited_item_ids or [],
            "refusal_reason": m.refusal_reason,
            "created_at": m.created_at.isoformat(),
        }
        for m in msgs[-50:]
    ]
