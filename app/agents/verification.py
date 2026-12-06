from __future__ import annotations

import re
from datetime import date

from app.agents.base import LLMClient, load_prompt
from app.agents.contracts import (
    ExtractionOutput,
    OrganizationOutput,
    SimplificationOutput,
    VerificationFlagDraft,
    VerificationOutput,
)
from app.agents.text_utils import NUMERIC_DATE_RE, normalize_ws
from app.core.config import get_settings

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_MED_GROUNDED_FIELDS = ("name", "strength", "dose", "frequency_text", "duration_text")


def _grounded(value: str | None, source: str) -> bool:
    """A structured value is grounded when it appears in the source text (ignoring case/spacing)."""
    if not value:
        return True
    return normalize_ws(value) in normalize_ws(source)


def run_verification_gate(
    pages: list[dict],
    extraction: ExtractionOutput,
    organization: OrganizationOutput,
    simplification: SimplificationOutput,
    llm: LLMClient | None = None,
) -> tuple[VerificationOutput, str]:
    """
    Run Agent 4 (Verification Gate): deterministic checks + LLM cross-check.
    Every item without open flags is marked verified; any issue raises a flag.
    """
    prompt_text, prompt_version = load_prompt("verification", "v1")
    settings = get_settings()
    client = llm or LLMClient()

    pages_by_num = {p["page_number"]: p for p in pages}
    simp_by_id = {s.temp_id: s.simplified_text for s in simplification.items}
    med_by_id = {m.temp_id: m for m in organization.medications}
    fu_by_id = {f.temp_id: f for f in organization.follow_ups}

    flags: list[VerificationFlagDraft] = []
    flagged_ids: set[str] = set()

    def _add_flag(temp_id: str | None, flag_type: str, detail: str) -> None:
        if temp_id:
            flagged_ids.add(temp_id)
        flags.append(VerificationFlagDraft(temp_id=temp_id, flag_type=flag_type, detail=detail))  # type: ignore[arg-type]

    # Track medication names to detect conflicts
    seen_meds: dict[str, tuple[str | None, str | None]] = {}

    for item in extraction.items:
        tid = item.temp_id

        # 1. Source span integrity
        if not item.source_spans:
            _add_flag(tid, "unsupported_claim", "Missing source span")
            continue

        span_valid = False
        min_page_conf = 1.0
        for sp in item.source_spans:
            page = pages_by_num.get(sp.page_number)
            if not page:
                continue
            page_text: str = page["text"]
            if 0 <= sp.char_start < sp.char_end <= len(page_text):
                if page_text[sp.char_start : sp.char_end] == sp.quoted_text:
                    span_valid = True
            if page.get("mean_confidence") is not None:
                min_page_conf = min(min_page_conf, float(page["mean_confidence"]))

        if not span_valid:
            _add_flag(tid, "unsupported_claim", "Source span offsets do not match document page text")

        # 2. OCR confidence threshold
        if min_page_conf < settings.ocr_min_confidence or item.confidence < settings.ocr_min_confidence:
            _add_flag(
                tid,
                "low_ocr_confidence",
                f"Confidence {min(min_page_conf, item.confidence):.2f} below threshold {settings.ocr_min_confidence:.2f}",
            )

        # 3. Numeric grounding check: numbers in simplified output must appear in source
        source_numbers = set(_NUMBER_RE.findall(item.raw_text))
        simp_text = simp_by_id.get(tid, "")
        simp_numbers = set(_NUMBER_RE.findall(simp_text))
        extra_numbers = simp_numbers - source_numbers
        if extra_numbers:
            _add_flag(
                tid,
                "unsupported_claim",
                f"Simplified text introduces numbers not in source: {sorted(extra_numbers)}",
            )

        # 4. Medication grounding, schedule & conflict checks
        if item.item_type == "medication":
            med = med_by_id.get(tid)
            if med:
                for field in _MED_GROUNDED_FIELDS:
                    if not _grounded(getattr(med, field), item.raw_text):
                        _add_flag(tid, "unsupported_claim", f"Medication {field.replace('_', ' ')} is not written in the source line")
                        break
            if med and med.frequency_code == "PRN":
                pass  # "as needed" is a stated frequency without fixed daily times
            elif not med or not med.schedules:
                _add_flag(tid, "missing", "Medication frequency/schedule could not be mapped from source")
            if med and (med.schedules or med.frequency_code == "PRN"):
                key = med.name.strip().lower()
                sig = (med.strength, med.frequency_text)
                if key in seen_meds and seen_meds[key] != sig:
                    _add_flag(tid, "conflict", f"Conflicting dose or frequency for {med.name}")
                seen_meds[key] = sig

        # 5. Follow-up date sanity check
        if item.item_type == "follow_up":
            nd = NUMERIC_DATE_RE.search(item.raw_text)
            if nd and int(nd.group(1)) <= 12 and int(nd.group(2)) <= 12 and nd.group(1) != nd.group(2):
                _add_flag(tid, "ambiguous", "Date format could be read as day/month or month/day")
            fu = fu_by_id.get(tid)
            if fu and fu.scheduled_date is not None:
                ref_date = extraction.discharge_date or date.today()
                if fu.scheduled_date < ref_date:
                    _add_flag(tid, "ambiguous", "Follow-up date is earlier than discharge/current date")
            elif fu and not fu.scheduled_date and not fu.relative_text:
                _add_flag(tid, "ambiguous", "Follow-up timing is unclear")

    # 6. Proposed items that could not be anchored to the source were discarded
    if extraction.unanchored_count:
        _add_flag(
            None,
            "unsupported_claim",
            f"{extraction.unanchored_count} AI-proposed item(s) could not be found in the document text and were not shown",
        )

    # 7. LLM cross-check for simplification_drift (when a live LLM is configured)
    client.last_engine = "rules"
    if client.is_live and extraction.items:
        pairs = [
            {"temp_id": it.temp_id, "raw_text": it.raw_text, "simplified_text": simp_by_id.get(it.temp_id, "")}
            for it in extraction.items
        ]
        res = client.try_complete_json(prompt_text, {"items": pairs})
        if isinstance(res, dict):
            client.last_engine = "llm"
            valid_ids = {it.temp_id for it in extraction.items}
            reasons = res.get("reasons") if isinstance(res.get("reasons"), dict) else {}
            for drift_id in res.get("drift_temp_ids") or []:
                if str(drift_id) in valid_ids:
                    reason = str(reasons.get(drift_id) or "AI cross-check found the plain-language text may differ from the source")
                    _add_flag(str(drift_id), "simplification_drift", reason[:300])

    verified_ids = [it.temp_id for it in extraction.items if it.temp_id not in flagged_ids]
    return VerificationOutput(verified_temp_ids=verified_ids, flags=flags), prompt_version
