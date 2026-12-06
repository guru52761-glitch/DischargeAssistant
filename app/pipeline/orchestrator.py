from __future__ import annotations

import time as time_mod
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agents.base import LLMClient, sha256_json
from app.agents.extraction import run_extraction_agent
from app.agents.organization import run_organization_agent
from app.agents.simplification import run_simplification_agent
from app.agents.verification import run_verification_gate
from app.core.encryption import get_encryptor
from app.core.logging import get_logger
from app.db.models.documents import DischargeDocument, DocumentPage
from app.db.models.engagement import Reminder
from app.db.models.enums import (
    AgentName,
    DocumentStatus,
    ExtractionMethod,
    FlagType,
    ItemStatus,
    ItemType,
    JobStatus,
    PipelineStage,
    ReminderStatus,
    ReminderType,
    Urgency,
)
from app.db.models.pipeline import (
    AgentRun,
    ExtractedItem,
    FollowUp,
    Instruction,
    Medication,
    MedicationSchedule,
    PipelineJob,
    Review,
    ReviewFlag,
    SourceSpan,
)
from app.db.models.verification import Hospital
from app.documents.pdf_text import DocumentReadError, extract_document_pages
from app.services.storage import get_storage

logger = get_logger(__name__)


def enqueue_document_pipeline(db: Session, document_id: uuid.UUID) -> PipelineJob:
    """Queue the initial text_extraction job for an uploaded document."""
    job = PipelineJob(
        document_id=document_id,
        stage=PipelineStage.TEXT_EXTRACTION,
        status=JobStatus.QUEUED,
    )
    db.add(job)
    return job


def create_reminders_for_document(db: Session, doc: DischargeDocument) -> None:
    """Create medication & follow-up reminders once a document is published."""
    now = datetime.now(timezone.utc)
    items = db.scalars(
        select(ExtractedItem).where(
            ExtractedItem.document_id == doc.id,
            ExtractedItem.status.in_([ItemStatus.VERIFIED, ItemStatus.CORRECTED]),
        )
    ).all()

    for item in items:
        if item.item_type == ItemType.MEDICATION and item.medication:
            for sched in item.medication.schedules:
                fire_dt = now.replace(
                    hour=sched.time_of_day.hour,
                    minute=sched.time_of_day.minute,
                    second=0,
                    microsecond=0,
                )
                if fire_dt <= now:
                    fire_dt += timedelta(days=1)
                db.add(
                    Reminder(
                        document_id=doc.id,
                        patient_id=doc.patient_id,
                        reminder_type=ReminderType.MEDICATION,
                        source_item_id=item.id,
                        fire_at=fire_dt,
                        recurrence="RRULE:FREQ=DAILY",
                        status=ReminderStatus.SCHEDULED,
                    )
                )
        elif item.item_type == ItemType.FOLLOW_UP and item.follow_up and item.follow_up.scheduled_date:
            d = item.follow_up.scheduled_date
            fire_dt = datetime(d.year, d.month, d.day, 9, 0, tzinfo=timezone.utc)
            db.add(
                Reminder(
                    document_id=doc.id,
                    patient_id=doc.patient_id,
                    reminder_type=ReminderType.FOLLOW_UP,
                    source_item_id=item.id,
                    fire_at=fire_dt,
                    status=ReminderStatus.SCHEDULED,
                )
            )


def run_full_pipeline_for_document(
    db: Session,
    document_id: uuid.UUID,
    llm: LLMClient | None = None,
) -> DischargeDocument:
    """Execute text extraction and the four document-processing agents sequentially."""
    doc = db.get(DischargeDocument, document_id)
    if not doc:
        raise ValueError(f"Document {document_id} not found")

    enc = get_encryptor()
    storage = get_storage()
    client = llm or LLMClient()

    try:
        _clear_previous_results(db, doc)
        doc.status_reason = None
        # Stage 1: Text extraction (PyMuPDF + OCR fallback, or plain text)
        doc.status = DocumentStatus.EXTRACTING_TEXT
        db.commit()

        raw_bytes = storage.read_decrypted(doc.storage_key)
        extracted_pages = extract_document_pages(raw_bytes, doc.mime_type)
        doc.page_count = len(extracted_pages)
        if not any(ep.text.strip() for ep in extracted_pages):
            raise DocumentReadError("No readable text was found in this document.")

        page_dicts: list[dict] = []
        page_id_by_num: dict[int, uuid.UUID] = {}
        for ep in extracted_pages:
            img_key = storage.save_encrypted(ep.image_bytes, prefix="pages")[0] if ep.image_bytes else None
            page_row = DocumentPage(
                document_id=doc.id,
                page_number=ep.page_number,
                extraction_method=ExtractionMethod(ep.extraction_method),
                text=enc.encrypt_text(ep.text) or "",
                words=ep.words,
                mean_confidence=ep.mean_confidence,
                image_storage_key=img_key,
            )
            db.add(page_row)
            db.flush()
            page_id_by_num[ep.page_number] = page_row.id
            page_dicts.append(
                {
                    "page_number": ep.page_number,
                    "text": ep.text,
                    "mean_confidence": ep.mean_confidence,
                }
            )

        # Stage 2: Extraction Agent
        doc.status = DocumentStatus.EXTRACTING
        db.commit()
        t0 = time_mod.monotonic()
        ext_out, ext_pv = run_extraction_agent(page_dicts, llm=client)
        ext_run = AgentRun(
            document_id=doc.id,
            agent=AgentName.EXTRACTION,
            model_provider=client.engine_label()[0],
            model_id=client.engine_label()[1],
            prompt_version=ext_pv,
            input_sha256=sha256_json({"pages": len(page_dicts)}),
            output=ext_out.model_dump(mode="json"),
            duration_ms=int((time_mod.monotonic() - t0) * 1000),
            status=JobStatus.SUCCEEDED,
        )
        db.add(ext_run)
        db.flush()
        if ext_out.discharge_date:
            doc.discharge_date = ext_out.discharge_date
        if not ext_out.items:
            raise DocumentReadError(
                "No discharge details (medicines, follow-ups, instructions) were found. "
                "Check that this is a hospital discharge summary."
            )

        # Stage 3: Organization Agent
        doc.status = DocumentStatus.ORGANIZING
        db.commit()
        t0 = time_mod.monotonic()
        org_out, org_pv = run_organization_agent(ext_out, llm=client)
        db.add(
            AgentRun(
                document_id=doc.id,
                agent=AgentName.ORGANIZATION,
                model_provider=client.engine_label()[0],
                model_id=client.engine_label()[1],
                prompt_version=org_pv,
                input_sha256=sha256_json(ext_out.model_dump(mode="json")),
                output=org_out.model_dump(mode="json"),
                duration_ms=int((time_mod.monotonic() - t0) * 1000),
                status=JobStatus.SUCCEEDED,
            )
        )
        db.flush()

        # Stage 4: Simplification Agent
        doc.status = DocumentStatus.SIMPLIFYING
        db.commit()
        t0 = time_mod.monotonic()
        simp_out, simp_pv = run_simplification_agent(ext_out, org_out, llm=client)
        db.add(
            AgentRun(
                document_id=doc.id,
                agent=AgentName.SIMPLIFICATION,
                model_provider=client.engine_label()[0],
                model_id=client.engine_label()[1],
                prompt_version=simp_pv,
                input_sha256=sha256_json(org_out.model_dump(mode="json")),
                output=simp_out.model_dump(mode="json"),
                duration_ms=int((time_mod.monotonic() - t0) * 1000),
                status=JobStatus.SUCCEEDED,
            )
        )
        db.flush()

        # Stage 5: Verification Gate
        doc.status = DocumentStatus.VERIFYING
        db.commit()
        t0 = time_mod.monotonic()
        ver_out, ver_pv = run_verification_gate(page_dicts, ext_out, org_out, simp_out, llm=client)
        db.add(
            AgentRun(
                document_id=doc.id,
                agent=AgentName.VERIFICATION,
                model_provider=client.engine_label()[0],
                model_id=client.engine_label()[1],
                prompt_version=ver_pv,
                input_sha256=sha256_json(simp_out.model_dump(mode="json")),
                output=ver_out.model_dump(mode="json"),
                duration_ms=int((time_mod.monotonic() - t0) * 1000),
                status=JobStatus.SUCCEEDED,
            )
        )
        db.flush()

        # Persist ExtractedItems, SourceSpans, Medications, FollowUps, Instructions, ReviewFlags
        simp_map = {s.temp_id: s.simplified_text for s in simp_out.items}
        med_map = {m.temp_id: m for m in org_out.medications}
        fu_map = {f.temp_id: f for f in org_out.follow_ups}
        inst_map = {i.temp_id: i for i in org_out.instructions}
        verified_set = set(ver_out.verified_temp_ids)

        item_id_by_temp: dict[str, uuid.UUID] = {}
        for idx, raw_item in enumerate(ext_out.items, start=1):
            item_status = ItemStatus.VERIFIED if raw_item.temp_id in verified_set else ItemStatus.FLAGGED
            item_row = ExtractedItem(
                document_id=doc.id,
                item_type=ItemType(raw_item.item_type),
                raw_text=enc.encrypt_text(raw_item.raw_text) or "",
                simplified_text=enc.encrypt_text(simp_map.get(raw_item.temp_id)),
                confidence=raw_item.confidence,
                status=item_status,
                display_order=idx,
                created_by_run=ext_run.id,
            )
            db.add(item_row)
            db.flush()
            item_id_by_temp[raw_item.temp_id] = item_row.id

            for sp in raw_item.source_spans:
                page_uuid = page_id_by_num.get(sp.page_number)
                if page_uuid:
                    db.add(
                        SourceSpan(
                            item_id=item_row.id,
                            page_id=page_uuid,
                            char_start=sp.char_start,
                            char_end=sp.char_end,
                            bbox=sp.bbox,
                            quoted_text=enc.encrypt_text(sp.quoted_text) or "",
                        )
                    )

            if raw_item.temp_id in med_map:
                m = med_map[raw_item.temp_id]
                med_row = Medication(
                    item_id=item_row.id,
                    name=enc.encrypt_text(m.name) or "",
                    strength=m.strength,
                    dose=m.dose,
                    route=m.route,
                    frequency_text=m.frequency_text,
                    frequency_code=m.frequency_code,
                    timing_notes=m.timing_notes,
                    with_food=m.with_food,
                    duration_text=m.duration_text,
                    duration_days=m.duration_days,
                )
                db.add(med_row)
                db.flush()
                for sched in m.schedules:
                    db.add(
                        MedicationSchedule(
                            medication_item_id=med_row.item_id,
                            time_of_day=sched.time_of_day,
                            slot_label=sched.slot_label,
                            mapping_rule=sched.mapping_rule,
                        )
                    )

            if raw_item.temp_id in fu_map:
                f = fu_map[raw_item.temp_id]
                db.add(
                    FollowUp(
                        item_id=item_row.id,
                        with_whom=enc.encrypt_text(f.with_whom),
                        scheduled_date=f.scheduled_date,
                        scheduled_time=f.scheduled_time,
                        relative_text=f.relative_text,
                        location=f.location,
                        purpose=enc.encrypt_text(f.purpose),
                    )
                )

            if raw_item.temp_id in inst_map:
                inst = inst_map[raw_item.temp_id]
                db.add(
                    Instruction(
                        item_id=item_row.id,
                        category=ItemType(inst.category),
                        urgency=Urgency(inst.urgency) if inst.urgency else None,
                    )
                )

        for fl in ver_out.flags:
            db.add(
                ReviewFlag(
                    item_id=item_id_by_temp.get(fl.temp_id) if fl.temp_id else None,
                    document_id=doc.id,
                    flag_type=FlagType(fl.flag_type),
                    detail=fl.detail,
                    raised_by=AgentName.VERIFICATION,
                )
            )

        if ver_out.flags:
            doc.status = DocumentStatus.NEEDS_REVIEW
        else:
            requires_signoff = False
            if doc.hospital_id:
                hospital = db.get(Hospital, doc.hospital_id)
                requires_signoff = bool(hospital and hospital.requires_doctor_signoff)
            if requires_signoff:
                doc.status = DocumentStatus.VERIFIED
            else:
                doc.status = DocumentStatus.PUBLISHED
                doc.published_at = datetime.now(timezone.utc)
                db.flush()
                create_reminders_for_document(db, doc)

        db.commit()
        db.refresh(doc)
        return doc
    except Exception as exc:
        logger.error("Pipeline failed", extra={"extra_data": {"document_id": str(document_id), "err": type(exc).__name__}})
        db.rollback()
        doc = db.get(DischargeDocument, document_id)
        if doc is not None:
            if isinstance(exc, DocumentReadError):
                doc.status = DocumentStatus.REJECTED
                doc.status_reason = str(exc)
            else:
                doc.status = DocumentStatus.FAILED
                doc.status_reason = f"Processing failed ({type(exc).__name__}). You can retry."
            db.commit()
        raise


def _clear_previous_results(db: Session, doc: DischargeDocument) -> None:
    """Remove output of an earlier run so a document can be reprocessed safely."""
    item_ids = list(db.scalars(select(ExtractedItem.id).where(ExtractedItem.document_id == doc.id)).all())
    if item_ids:
        db.execute(delete(Reminder).where(Reminder.document_id == doc.id))
        db.execute(delete(Review).where(Review.item_id.in_(item_ids)))
        db.execute(delete(ReviewFlag).where(ReviewFlag.document_id == doc.id))
        for item in db.scalars(select(ExtractedItem).where(ExtractedItem.id.in_(item_ids))).all():
            db.delete(item)
        db.flush()
    db.execute(delete(AgentRun).where(AgentRun.document_id == doc.id))
    for page in list(doc.pages):
        if page.image_storage_key:
            get_storage().delete_file(page.image_storage_key)
        db.delete(page)
    db.flush()
    db.expire(doc, ["pages"])


def run_pipeline_job(document_id: uuid.UUID) -> None:
    """Run the pipeline for a document in its own session, tracking the queued job row."""
    from app.db.session import SessionLocal

    with SessionLocal() as db:
        job = db.scalar(
            select(PipelineJob)
            .where(PipelineJob.document_id == document_id, PipelineJob.status == JobStatus.QUEUED)
            .order_by(PipelineJob.created_at.desc())
        )
        if job:
            job.status = JobStatus.RUNNING
            job.locked_at = datetime.now(timezone.utc)
            job.locked_by = "api-background"
            job.attempts += 1
            db.commit()
        try:
            run_full_pipeline_for_document(db, document_id)
            if job:
                job.status = JobStatus.SUCCEEDED
                db.commit()
        except Exception as exc:
            if job:
                job = db.get(PipelineJob, job.id)
                if job:
                    job.status = JobStatus.FAILED
                    job.last_error = type(exc).__name__
                    db.commit()
