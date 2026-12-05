"""Organization Agent: normalizes extracted items into typed structures.

All normalization goes through documented rules (frequency_map, drug/date
parsers). Anything not stated stays NULL and is later flagged by the gate.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from app.agents.base import AGENT_PROMPT_VERSION, make_agent_run
from app.agents.contracts import (
    OrganizationOutput,
    OrganizedFollowUp,
    OrganizedInstruction,
    OrganizedItem,
    OrganizedMedication,
    ScheduleSlot,
)
from app.agents.frequency_map import map_frequency, slot_time
from app.agents.parsing import (
    duration_days,
    parse_date,
    parse_medication_line,
    relative_days,
)
from app.db.models import (
    ExtractedItem,
    FollowUp,
    Instruction,
    Medication,
    MedicationSchedule,
    SourceSpan,
)
from app.documents.pdf_text import ExtractedPage


def _persist_span(db, item_row: ExtractedItem, page: ExtractedPage, span_ref) -> None:
    db.add(
        SourceSpan(
            item_id=item_row.id,
            page_id=page.id,
            char_start=span_ref.char_start,
            char_end=span_ref.char_end,
            quoted_text=span_ref.quoted_text,
        )
    )


def organize_document(db, document, extraction_output, resolved, pages: list[ExtractedPage]):
    """Create extracted_items rows plus their typed detail rows and schedules."""
    page_by_number = {p.page_number: p for p in pages}
    organized = OrganizationOutput()
    created_items: list[ExtractedItem] = []
    # Reference date for relative follow-ups: discharge date or upload date.
    reference = document.discharge_date or (
        document.created_at.date() if isinstance(document.created_at, datetime) else date.today()
    )

    for display_order, (raw, info) in enumerate(zip(extraction_output.items, resolved, strict=False)):
        page = page_by_number.get(info["page_number"])
        if page is None or not raw.source_spans:
            continue
        item_row = ExtractedItem(
            document_id=document.id,
            item_type=raw.item_type,
            raw_text=raw.raw_text,
            confidence=raw.confidence,
            status="pending",
            display_order=display_order,
        )
        db.add(item_row)
        db.flush()
        for span in raw.source_spans:
            if span.page_number in page_by_number:
                _persist_span(db, item_row, page_by_number[span.page_number], span)

        organized_item = OrganizedItem(item_id=item_row.id, item_type=raw.item_type)

        if raw.item_type == "medication":
            fields = parse_medication_line(raw.raw_text)
            frequency_text = fields["frequency_text"]
            code, slots, rule = map_frequency(frequency_text)
            days = duration_days(fields["duration_text"])
            med = Medication(
                item_id=item_row.id,
                name=fields["name"] or raw.raw_text.split()[0],
                strength=fields["strength"],
                dose=fields["dose"],
                route=fields["route"],
                frequency_text=frequency_text,
                frequency_code=code,
                timing_notes=fields["timing_notes"],
                with_food=fields["with_food"],
                duration_text=fields["duration_text"],
                duration_days=days,
                start_date=reference if days else None,
            )
            if med.start_date and days:
                med.end_date = med.start_date + timedelta(days=days - 1)
            db.add(med)
            db.flush()
            schedule_slots = []
            for slot in slots:
                time_str = slot_time(slot)
                hour, minute = (int(x) for x in time_str.split(":"))
                db.add(
                    MedicationSchedule(
                        medication_item_id=med.item_id,
                        time_of_day=time(hour, minute),
                        slot_label=slot,
                        mapping_rule=rule or "none",
                    )
                )
                schedule_slots.append(
                    ScheduleSlot(slot_label=slot, time_of_day=time_str, mapping_rule=rule or "none")
                )
            organized_item.medication = OrganizedMedication(
                name=med.name,
                strength=med.strength,
                dose=med.dose,
                route=med.route,
                frequency_text=med.frequency_text,
                frequency_code=med.frequency_code,
                timing_notes=med.timing_notes,
                with_food=med.with_food,
                duration_text=med.duration_text,
                duration_days=med.duration_days,
                schedule=schedule_slots,
            )

        elif raw.item_type == "follow_up":
            text = raw.raw_text
            explicit = parse_date(text)
            rel_days = relative_days(text)
            scheduled = explicit or (reference + timedelta(days=rel_days) if rel_days else None)
            with_whom = None
            lowered = text.lower()
            for marker in ("dr.", "doctor", "opd", "department", "clinic"):
                if marker in lowered:
                    with_whom = text.strip()
                    break
            follow_up = FollowUp(
                item_id=item_row.id,
                with_whom=with_whom,
                scheduled_date=scheduled,
                relative_text=text if (rel_days or "day" in lowered or "week" in lowered) else None,
                purpose=text,
            )
            db.add(follow_up)
            organized_item.follow_up = OrganizedFollowUp(
                with_whom=follow_up.with_whom,
                scheduled_date=scheduled.isoformat() if scheduled else None,
                relative_text=follow_up.relative_text,
                purpose=follow_up.purpose,
            )

        else:
            category = raw.item_type
            urgency = None
            lowered = raw.raw_text.lower()
            if category == "warning_sign":
                urgency = "emergency" if ("emergency" in lowered or "108" in lowered or "immediately" in lowered) else "contact_doctor"
            instruction = Instruction(item_id=item_row.id, category=category, urgency=urgency)
            db.add(instruction)
            organized_item.instruction = OrganizedInstruction(category=category, urgency=urgency)

        organized.items.append(organized_item)
        created_items.append(item_row)

    db.flush()
    run = make_agent_run(
        document_id=document.id,
        agent="organization",
        prompt_version=AGENT_PROMPT_VERSION,
        input_text="\n".join(i.raw_text for i in extraction_output.items),
        output=organized.model_dump(),
        model_provider="deterministic",
        model_id="frequency_map+v1",
        duration_ms=0,
    )
    db.add(run)
    db.flush()
    return organized, created_items
