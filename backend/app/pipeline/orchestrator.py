"""Pipeline orchestrator: document state machine + stage execution.

Runs inline (background thread) in development, or via `python -m app.pipeline.worker`
which polls `pipeline_jobs` with SKIP LOCKED semantics (SQLite-safe variant).
"""

from __future__ import annotations

import traceback

from sqlalchemy.orm import Session

from app.agents.extraction import run_extraction
from app.agents.llm import get_llm_client
from app.agents.organization import organize_document
from app.agents.simplification import run_simplification
from app.agents.verification import open_flag_count, verify_document
from app.core.config import settings
from app.core.logging import get_logger, log_event
from app.db.base import DocumentStatus, PipelineStage
from app.db.models import DischargeDocument, DocumentPage, PipelineJob
from app.db.session import SessionLocal
from app.documents.ocr.factory import get_ocr_engine
from app.documents.pdf_text import parse_image, parse_pdf
from app.services.reminders import create_reminders_for_document
from app.services.storage import read_document_file, store_page_image
from app.voice.prompts.voice_config import voice_prompt_summary

logger = get_logger("pipeline")

STAGE_STATUS = {
    PipelineStage.TEXT_EXTRACTION: DocumentStatus.EXTRACTING_TEXT,
    PipelineStage.EXTRACTION: DocumentStatus.EXTRACTING,
    PipelineStage.ORGANIZATION: DocumentStatus.ORGANIZING,
    PipelineStage.SIMPLIFICATION: DocumentStatus.SIMPLIFYING,
    PipelineStage.VERIFICATION: DocumentStatus.VERIFYING,
}


def enqueue(document_id: str, first_stage: str = PipelineStage.TEXT_EXTRACTION) -> None:
    db = SessionLocal()
    try:
        db.add(PipelineJob(document_id=document_id, stage=first_stage, status="queued"))
        db.commit()
    finally:
        db.close()


def run_document(db: Session, document_id: str) -> None:
    """Run all stages for a document in one transaction. Raises on failure."""
    document = db.get(DischargeDocument, document_id)
    if document is None:
        return
    llm = get_llm_client()

    # 1. text extraction -------------------------------------------------
    _set_status(db, document, DocumentStatus.EXTRACTING_TEXT)
    _stage_text_extraction(db, document)

    # 2-3. extraction + organization -------------------------------------
    _set_status(db, document, DocumentStatus.EXTRACTING)
    pages = (
        db.query(DocumentPage)
        .filter(DocumentPage.document_id == document.id)
        .order_by(DocumentPage.page_number)
        .all()
    )
    page_dicts = [{"page_number": p.page_number, "text": p.text} for p in pages]
    extraction_output, resolved = run_extraction(db, document, page_dicts, llm=llm)
    if not extraction_output.items:
        document.status = DocumentStatus.REJECTED
        document.status_reason = "No discharge instructions could be read from this document."
        db.flush()
        return
    _set_status(db, document, DocumentStatus.ORGANIZING)
    organized, items = organize_document(db, document, extraction_output, resolved, pages)
    if not items:
        document.status = DocumentStatus.REJECTED
        document.status_reason = "No traceable items could be created from this document."
        db.flush()
        return

    # 4. simplification ---------------------------------------------------
    _set_status(db, document, DocumentStatus.SIMPLIFYING)
    run_simplification(db, document, items, llm=llm)

    # 5. verification gate ------------------------------------------------
    _set_status(db, document, DocumentStatus.VERIFYING)
    verify_document(db, document, items, llm=llm)

    # 6. outcome -----------------------------------------------------------
    flags = open_flag_count(db, document.id)
    if flags:
        document.status = DocumentStatus.NEEDS_REVIEW
        document.status_reason = f"{flags} item(s) need review."
    else:
        document.status = DocumentStatus.VERIFIED
        document.status_reason = None
        _maybe_publish(db, document)
    db.flush()
    log_event(logger, "pipeline.completed", document_id=document.id, status=document.status)


def _set_status(db: Session, document: DischargeDocument, status: str) -> None:
    document.status = status
    db.flush()


def _stage_text_extraction(db: Session, document: DischargeDocument) -> None:
    data = read_document_file(document.storage_key)
    engine = get_ocr_engine()
    if document.mime_type == "application/pdf":
        pages = parse_pdf(data, engine, settings.max_pages)
    else:
        pages = parse_image(data, engine)
    document.page_count = len(pages)
    for page in pages:
        image_key = None
        if page.image_png:
            image_key = store_page_image(page.image_png, document.id, page.page_number)
        db.add(
            DocumentPage(
                document_id=document.id,
                page_number=page.page_number,
                extraction_method=page.method,
                text=page.text,
                words=[
                    {
                        "text": w.text,
                        "char_start": w.char_start,
                        "char_end": w.char_end,
                        "bbox": w.bbox,
                        "confidence": w.confidence,
                    }
                    for w in page.words
                ],
                mean_confidence=page.mean_confidence,
                image_storage_key=image_key,
            )
        )
    db.flush()


def _maybe_publish(db: Session, document: DischargeDocument) -> None:
    """Publish automatically unless the hospital requires doctor sign-off."""
    requires_signoff = False
    if document.hospital_id:
        from app.db.models import Hospital

        hospital = db.get(Hospital, document.hospital_id)
        requires_signoff = bool(hospital and hospital.requires_doctor_signoff)
    if requires_signoff:
        return
    publish(db, document)


def publish(db: Session, document: DischargeDocument) -> None:
    from datetime import UTC, datetime

    document.status = DocumentStatus.PUBLISHED
    document.published_at = datetime.now(UTC)
    create_reminders_for_document(db, document)
    db.flush()


def process_document_job(document_id: str) -> None:
    """Entry point used by the background thread; manages its own session."""
    db = SessionLocal()
    try:
        run_document(db, document_id)
        db.commit()
    except Exception:
        db.rollback()
        logger.error("pipeline.failed document_id=%s error=%s", document_id, traceback.format_exc(limit=1))
        try:
            doc = db.get(DischargeDocument, document_id)
            if doc is not None:
                doc.status = DocumentStatus.FAILED
                doc.status_reason = "Processing failed. Please try re-uploading the document."
                db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()


__all__ = [
    "enqueue",
    "process_document_job",
    "publish",
    "run_document",
    "voice_prompt_summary",
]
