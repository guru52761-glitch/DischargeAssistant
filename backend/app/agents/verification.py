"""Verification Gate: deterministic checks + (optional) LLM cross-check.

Deterministic checks always run (ARCHITECTURE.md §4.2):
  * every item has source spans that exist verbatim in the stored page text
  * numbers in simplified text must appear in the source
  * medication without a documented frequency mapping -> ambiguous
  * duplicate medication with a different dose/strength -> conflict
  * OCR confidence below threshold -> low_ocr_confidence
  * follow-up dates that cannot be derived -> ambiguous
  * name or dose missing -> missing
Items with no findings become `verified`; items with findings become `flagged`.
"""

from __future__ import annotations

from collections import defaultdict

from app.agents.base import AGENT_PROMPT_VERSION, make_agent_run
from app.agents.contracts import VerificationFinding, VerificationOutput
from app.agents.parsing import numbers_in
from app.core.config import settings
from app.db.models import (
    DocumentPage,
    ExtractedItem,
    ReviewFlag,
    SourceSpan,
)


def _flag(findings: list[VerificationFinding], item_id: str | None, flag_type: str, detail: str):
    findings.append(VerificationFinding(item_id=item_id, flag_type=flag_type, detail=detail))


def verify_document(db, document, items: list[ExtractedItem], llm=None) -> VerificationOutput:
    findings: list[VerificationFinding] = []
    pages = {p.id: p for p in db.query(DocumentPage).filter(DocumentPage.document_id == document.id)}
    spans_by_item: dict[str, list[SourceSpan]] = defaultdict(list)
    for span in db.query(SourceSpan).filter(
        SourceSpan.item_id.in_([i.id for i in items] or [""])
    ):
        spans_by_item[span.item_id].append(span)

    # ── per-item deterministic checks ──────────────────────────────────
    med_names: dict[str, list[ExtractedItem]] = defaultdict(list)
    for item in items:
        spans = spans_by_item.get(item.id, [])
        if not spans:
            _flag(findings, item.id, "missing", "Item has no source span in the document.")
            item.status = "flagged"
            continue
        source_text = ""
        for span in spans:
            page = pages.get(span.page_id)
            if page is None:
                _flag(findings, item.id, "missing", "Source page is missing.")
                continue
            expected = page.text[span.char_start : span.char_end]
            if expected.strip() != span.quoted_text.strip():
                _flag(
                    findings,
                    item.id,
                    "unsupported_claim",
                    "Quoted source text does not match the stored page text.",
                )
            source_text += " " + expected
            if page.mean_confidence is not None and page.mean_confidence < settings.ocr_min_confidence:
                _flag(
                    findings,
                    item.id,
                    "low_ocr_confidence",
                    f"OCR confidence {page.mean_confidence:.2f} is below "
                    f"{settings.ocr_min_confidence:.2f} for this page.",
                )

        # numbers in simplified text must be supported by the source span
        if item.simplified_text:
            simplified_numbers = numbers_in(item.simplified_text)
            allowed = numbers_in(item.raw_text) | numbers_in(source_text)
            # clock times are derived only through documented mapping rules; allow slot times
            extra = simplified_numbers - allowed
            if item.item_type == "medication":
                allowed_times = {"08", "14", "18", "21", "00"}
                extra = {n for n in extra if n not in allowed_times}
            if extra:
                _flag(
                    findings,
                    item.id,
                    "unsupported_claim",
                    "Simplified text contains values not found in the source.",
                )

        if item.item_type == "medication" and item.medication is not None:
            med = item.medication
            med_names[med.name.lower()].append(item)
            if not med.name:
                _flag(findings, item.id, "missing", "Medicine name is missing.")
            if not med.dose and not med.strength:
                _flag(findings, item.id, "missing", "Dose and strength are missing.")
            if med.frequency_text and not med.frequency_code:
                _flag(
                    findings,
                    item.id,
                    "ambiguous",
                    f"Frequency '{med.frequency_text}' has no documented mapping rule.",
                )
            if not med.frequency_text:
                _flag(findings, item.id, "ambiguous", "Frequency is not stated in the document.")
            from app.agents.frequency_map import is_prn

            if med.frequency_code and not med.schedules and not is_prn(med.frequency_code):
                _flag(findings, item.id, "missing", "No schedule slot was generated for this medicine.")
            if med.duration_days is None and med.duration_text:
                _flag(findings, item.id, "ambiguous", "Duration could not be interpreted.")

        if item.item_type == "follow_up" and item.follow_up is not None:
            if item.follow_up.scheduled_date is None and item.follow_up.relative_text is None:
                _flag(findings, item.id, "ambiguous", "Follow-up date is not stated.")

    # ── conflicts across duplicate medication names ────────────────────
    for name, group in med_names.items():
        if len(group) < 2:
            continue
        variants = {(i.medication.strength, i.medication.dose, i.medication.frequency_code) for i in group}
        if len(variants) > 1:
            for item in group:
                _flag(
                    findings,
                    item.id,
                    "conflict",
                    f"Medicine '{name}' is listed more than once with different dose/frequency.",
                )

    # ── LLM cross-check for simplification drift (only with a real LLM) ─
    if llm is not None and getattr(llm, "provider", "mock") != "mock":
        try:
            findings.extend(_llm_cross_check(llm, items, spans_by_item, pages))
        except Exception:
            pass  # deterministic checks are authoritative; cross-check is additive

    # ── persist findings as review flags and set item statuses ─────────
    by_item: dict[str, list[VerificationFinding]] = defaultdict(list)
    for finding in findings:
        by_item[finding.item_id or ""].append(finding)
        db.add(
            ReviewFlag(
                item_id=finding.item_id,
                document_id=document.id,
                flag_type=finding.flag_type,
                detail=finding.detail,
                raised_by="verification",
                status="open",
            )
        )
    for item in items:
        if item.id in by_item:
            item.status = "flagged"
        else:
            item.status = "verified"

    output = VerificationOutput(findings=findings)
    db.flush()
    run = make_agent_run(
        document_id=document.id,
        agent="verification",
        prompt_version=AGENT_PROMPT_VERSION,
        input_text="\n".join(i.raw_text for i in items),
        output=output.model_dump(),
        model_provider=getattr(llm, "provider", "deterministic"),
        model_id=getattr(llm, "model_id", "gate+v1"),
        duration_ms=0,
    )
    db.add(run)
    db.flush()
    return output


def _llm_cross_check(llm, items, spans_by_item, pages) -> list[VerificationFinding]:
    from app.agents.base import load_prompt
    from app.agents.llm import extract_json_block

    findings: list[VerificationFinding] = []
    payload_lines = []
    for item in items:
        if not item.simplified_text:
            continue
        source = " ".join(
            pages[s.page_id].text[s.char_start : s.char_end]
            for s in spans_by_item.get(item.id, [])
            if s.page_id in pages
        )
        payload_lines.append(
            f"[item:{item.id}]\nSOURCE: {source[:600]}\nSIMPLIFIED: {item.simplified_text[:600]}"
        )
    if not payload_lines:
        return findings
    result = llm.complete_json(load_prompt("verification"), "\n\n".join(payload_lines))
    data = extract_json_block(result.text)
    for entry in data.get("results", []):
        if entry.get("verdict") == "drift":
            findings.append(
                VerificationFinding(
                    item_id=entry.get("item_id"),
                    flag_type="simplification_drift",
                    detail=(entry.get("reason") or "Plain-language text drifts from the source.")[:280],
                )
            )
    return findings


def open_flag_count(db, document_id: str) -> int:
    return (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == document_id, ReviewFlag.status == "open")
        .count()
    )
