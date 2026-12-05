"""Text Patient Assistance Agent endpoint (grounded, citation-enforced)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents.llm import get_llm_client
from app.agents.patient_assistance import DISCLAIMER, answer_question
from app.api.deps import get_current_user, patient_document_or_404
from app.db.base import DocumentStatus
from app.db.models import ChatMessage, DischargeDocument, ExtractedItem, User
from app.db.session import get_db
from app.schemas import ChatMessageOut, ChatRequest, ChatResponse, CitationOut

router = APIRouter(tags=["chat"])

ANSWERABLE_STATUSES = {DocumentStatus.PUBLISHED, DocumentStatus.VERIFIED, DocumentStatus.NEEDS_REVIEW}


def _verified_items(db: Session, document: DischargeDocument) -> list[dict]:
    items = (
        db.query(ExtractedItem)
        .filter(
            ExtractedItem.document_id == document.id,
            ExtractedItem.status.in_(["verified", "corrected"]),
        )
        .order_by(ExtractedItem.display_order)
        .all()
    )
    return [
        {
            "id": item.id,
            "type": item.item_type,
            "text": item.effective_text,
            "raw": item.raw_text,
        }
        for item in items
    ]


def _label(item: dict) -> str:
    text = item["text"]
    return text if len(text) <= 90 else text[:87] + "..."


@router.post("/documents/{document_id}/chat", response_model=ChatResponse)
def chat(
    document_id: str,
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = patient_document_or_404(db, user, document_id)
    if doc.status not in ANSWERABLE_STATUSES:
        from app.core.errors import api_error

        raise api_error(409, "not_ready", "The assistant is available once your document is processed.")

    items = _verified_items(db, doc)
    db.add(ChatMessage(patient_id=doc.patient_id, document_id=doc.id, role="user", content=payload.message))

    answer = answer_question(payload.message, items, llm=get_llm_client())
    by_id = {i["id"]: i for i in items}
    citations = [
        CitationOut(item_id=cid, label=_label(by_id[cid])) for cid in answer.cited_item_ids if cid in by_id
    ]
    db.add(
        ChatMessage(
            patient_id=doc.patient_id,
            document_id=doc.id,
            role="assistant",
            content=answer.answer,
            cited_item_ids=answer.cited_item_ids,
            refusal_reason=answer.refusal_reason,
        )
    )
    return ChatResponse(
        answer=answer.answer,
        cited_item_ids=answer.cited_item_ids,
        citations=citations,
        refusal_reason=answer.refusal_reason,
        escalation=answer.escalation,
        disclaimer=DISCLAIMER,
    )


@router.get("/documents/{document_id}/chat", response_model=list[ChatMessageOut])
def chat_history(
    document_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    doc = patient_document_or_404(db, user, document_id)
    rows = (
        db.query(ChatMessage)
        .filter(ChatMessage.document_id == doc.id)
        .order_by(ChatMessage.created_at)
        .limit(100)
        .all()
    )
    return [
        ChatMessageOut(
            id=r.id,
            role=r.role,
            content=r.content,
            cited_item_ids=r.cited_item_ids,
            refusal_reason=r.refusal_reason,
            created_at=r.created_at.isoformat() if r.created_at else None,
        )
        for r in rows
    ]
