"""Agent 1 — Extraction Agent.

Live LLM mode: the model proposes items with verbatim quotes; every quote is anchored to
exact character offsets in the page text. Unanchored proposals are discarded.
Rule mode (default / fallback): a deterministic, section-aware line classifier.
Either way every item carries a source span that matches the page text exactly.
"""

from __future__ import annotations

import re
from datetime import date

from pydantic import ValidationError

from app.agents.base import LLMClient, load_prompt
from app.agents.contracts import ExtractionOutput, RawExtractedItem, SourceSpanContract
from app.agents.text_utils import anchor_quote, find_date

ITEM_TYPES = {
    "diagnosis",
    "summary",
    "medication",
    "follow_up",
    "precaution",
    "warning_sign",
    "diet",
    "activity",
    "other",
}

# Section headers (order matters: more specific first)
_HEADERS: list[tuple[str, str]] = [
    ("warning_sign", r"warning\s*signs?|red\s*flags?|danger\s*signs?|emergency\s*signs?|"
                     r"when\s+to\s+seek\s+(?:urgent\s+|immediate\s+)?(?:medical\s+)?(?:help|care|attention)|"
                     r"seek\s+(?:urgent\s+|immediate\s+)?(?:medical\s+)?(?:help|care|attention)\s+if|"
                     r"return\s+to\s+(?:the\s+)?(?:hospital|emergency|er)(?:\s+(?:immediately|if))?"),
    ("follow_up", r"follow[- ]?up(?:\s+(?:plan|visits?|appointments?|instructions|advice))?|"
                  r"review(?:\s+(?:after|on|in))?|appointments?|next\s+visit|revisit"),
    ("medication", r"(?:discharge\s+|current\s+|home\s+)?(?:medications?|medicines?|prescriptions?|drugs|rx)"
                   r"(?:\s+(?:on\s+discharge|at\s+discharge|advised|prescribed))?"),
    ("diagnosis", r"(?:final\s+|primary\s+|discharge\s+|provisional\s+|secondary\s+)?diagnos[ie]s"),
    ("summary", r"(?:brief\s+|clinical\s+|discharge\s+)?summary|hospital\s+course|course\s+in\s+(?:the\s+)?hospital|"
                r"reason\s+for\s+admission|presenting\s+complaints?"),
    ("diet", r"diet(?:ary)?(?:\s+(?:advice|instructions|plan))?|nutrition"),
    ("activity", r"activity|activities|exercise|physical\s+activity|rest"),
    ("precaution", r"precautions?|(?:discharge\s+|home\s+)?(?:advice|instructions)|home\s+care|care\s+at\s+home|"
                   r"wound\s+care|do'?s\s+and\s+don'?ts"),
]
_HEADER_RES = [
    (kind, re.compile(rf"^(?:{pat})(?:\s*[:\-–]\s*(?P<rest>.*)|\s+(?P<rest2>.+))?$", re.I))
    for kind, pat in _HEADERS
]
_BULLET_RE = re.compile(r"^(?:[-•*●▪◦]|\d{1,2}[.)]|\(?[a-z]\))\s+", re.I)
_KEY_VALUE_RE = re.compile(r"^[A-Za-z][A-Za-z /().'&-]{1,40}:\s*\S")
_MED_START_RE = re.compile(r"^(?:tab\.?|tablet|cap\.?|capsule|syp\.?|syrup|inj\.?|injection|oint\.?|drops?)\s+\S", re.I)
_MED_HINT_RE = re.compile(
    r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu|units?)|tablets?|tabs?|caps?|capsules?|od|bd|bid|tds|tid|qid|hs|sos|prn|"
    r"[01]\s*[-–]\s*[01]\s*[-–]\s*[01]|once\s+(?:a\s+)?daily|twice\s+(?:a\s+)?daily|"
    r"(?:once|twice|three\s+times|four\s+times)\s+a\s+day)\b",
    re.I,
)
_DISCHARGE_DATE_RE = re.compile(r"(?:date\s+of\s+discharge|discharge\s+date|discharged\s+on)\s*[:\-]?\s*(.+)", re.I)


def _classify_header(line: str) -> tuple[str, str | None] | None:
    for kind, rx in _HEADER_RES:
        m = rx.match(line)
        if m:
            rest = (m.group("rest") or m.group("rest2") or "").strip()
            return kind, rest or None
    return None


_DOSE_UNIT_RE = re.compile(r"\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu|units?)\b", re.I)


def _looks_like_medication(content: str, is_bullet: bool) -> bool:
    if _MED_START_RE.match(content):
        return True
    return bool(is_bullet and _DOSE_UNIT_RE.search(content) and _MED_HINT_RE.search(content))


def _rules_extract(pages: list[dict]) -> ExtractionOutput:
    items: list[RawExtractedItem] = []
    discharge_dt: date | None = None
    counter = 1

    for page in pages:
        page_num = page["page_number"]
        text: str = page["text"]
        mean_conf = float(page.get("mean_confidence") or 1.0)
        section: str | None = None

        offset = 0
        for raw_line in text.splitlines(keepends=True):
            line_start = offset
            offset += len(raw_line)
            stripped = raw_line.strip()
            if not stripped:
                continue
            lead = len(raw_line) - len(raw_line.lstrip())
            start = line_start + lead

            if discharge_dt is None:
                m_dd = _DISCHARGE_DATE_RE.search(stripped)
                if m_dd:
                    discharge_dt, _ = find_date(m_dd.group(1))

            content = stripped
            content_start = start
            bullet = _BULLET_RE.match(stripped)
            if bullet:
                content = stripped[bullet.end():].strip()
                content_start = start + bullet.end()

            item_type: str | None = None
            header = _classify_header(content)
            if header:
                kind, rest = header
                section = kind
                if rest is None:
                    continue  # header-only line, e.g. "Medications:"
                item_type = kind
            elif _KEY_VALUE_RE.match(content) and not bullet and not _MED_START_RE.match(content):
                # e.g. "Patient Name: ..." ends any open section and is not an item
                section = None
                continue
            elif section == "medication":
                item_type = "medication" if (_MED_HINT_RE.search(content) or _MED_START_RE.match(content)) else None
            elif section in (None, "diagnosis", "summary", "follow_up") and _looks_like_medication(content, bool(bullet)):
                # A medicine line is never part of a diagnosis/summary paragraph
                item_type = "medication"
                section = "medication"
            elif section is not None:
                item_type = section

            if not item_type or len(content) < 3:
                continue
            # Keep the span on the item content (without the bullet marker)
            span_text = text[content_start : content_start + len(content)]
            items.append(
                RawExtractedItem(
                    temp_id=f"item_{counter}",
                    item_type=item_type,  # type: ignore[arg-type]
                    raw_text=span_text,
                    confidence=round(mean_conf, 3),
                    source_spans=[
                        SourceSpanContract(
                            page_number=page_num,
                            char_start=content_start,
                            char_end=content_start + len(span_text),
                            quoted_text=span_text,
                        )
                    ],
                )
            )
            counter += 1

    return ExtractionOutput(discharge_date=discharge_dt, items=items)


def _llm_extract(pages: list[dict], raw: dict) -> ExtractionOutput:
    pages_by_num = {p["page_number"]: p for p in pages}
    taken: dict[int, set[tuple[int, int]]] = {p["page_number"]: set() for p in pages}
    items: list[RawExtractedItem] = []
    unanchored = 0
    counter = 1

    for cand in raw.get("items") or []:
        if not isinstance(cand, dict):
            unanchored += 1
            continue
        item_type = str(cand.get("item_type") or "").strip().lower()
        if item_type not in ITEM_TYPES:
            item_type = "other"
        quote = str(cand.get("quote") or cand.get("raw_text") or "")
        try:
            page_num = int(cand.get("page_number") or 1)
        except (TypeError, ValueError):
            page_num = 1
        candidates = [page_num] + [n for n in pages_by_num if n != page_num]
        anchored = None
        for n in candidates:
            page = pages_by_num.get(n)
            if not page:
                continue
            span = anchor_quote(page["text"], quote, taken[n])
            if span:
                anchored = (n, span)
                break
        if not anchored:
            unanchored += 1
            continue
        n, (start, end) = anchored
        taken[n].add((start, end))
        page = pages_by_num[n]
        span_text = page["text"][start:end]
        try:
            conf = float(cand.get("confidence", 0.9))
        except (TypeError, ValueError):
            conf = 0.9
        page_conf = float(page.get("mean_confidence") or 1.0)
        items.append(
            RawExtractedItem(
                temp_id=f"item_{counter}",
                item_type=item_type,  # type: ignore[arg-type]
                raw_text=span_text,
                confidence=round(max(0.0, min(1.0, min(conf, page_conf))), 3),
                source_spans=[
                    SourceSpanContract(page_number=n, char_start=start, char_end=end, quoted_text=span_text)
                ],
            )
        )
        counter += 1

    # Order items as they appear in the document
    items.sort(key=lambda it: (it.source_spans[0].page_number, it.source_spans[0].char_start))
    for i, it in enumerate(items, start=1):
        it.temp_id = f"item_{i}"

    discharge_dt: date | None = None
    dd = raw.get("discharge_date")
    if isinstance(dd, str) and dd:
        try:
            parsed = date.fromisoformat(dd[:10])
        except ValueError:
            parsed = None
        # Only accept a discharge date that is literally supported by the document text
        full_text = "\n".join(p["text"] for p in pages)
        if parsed:
            for m in _DISCHARGE_DATE_RE.finditer(full_text):
                found, _ = find_date(m.group(1))
                if found == parsed:
                    discharge_dt = parsed
                    break
    if discharge_dt is None:
        discharge_dt = _rules_extract(pages).discharge_date

    return ExtractionOutput(discharge_date=discharge_dt, items=items, unanchored_count=unanchored)


def run_extraction_agent(
    pages: list[dict],
    llm: LLMClient | None = None,
) -> tuple[ExtractionOutput, str]:
    """Run Agent 1 (Extraction Agent). Returns (ExtractionOutput, prompt_version)."""
    client = llm or LLMClient()
    if client.is_live:
        prompt_text, prompt_version = load_prompt("extraction", "v2")
        raw = client.try_complete_json(
            prompt_text,
            {"pages": [{"page_number": p["page_number"], "text": p["text"]} for p in pages]},
        )
        if raw is not None:
            try:
                out = _llm_extract(pages, raw)
                if out.items:
                    client.last_engine = "llm"
                    return out, prompt_version
            except (ValidationError, ValueError, TypeError):
                client.errors.append("ExtractionParseError")

    client.last_engine = "rules"
    _, prompt_version = load_prompt("extraction", "v1")
    return _rules_extract(pages), f"{prompt_version}+rules"
