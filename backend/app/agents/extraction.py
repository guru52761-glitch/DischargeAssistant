"""Extraction Agent.

Deterministic, span-anchored extraction works with no LLM and is the default in
dev/test. When an LLM is configured it is asked to refine the extraction, but
only items whose spans validate against the stored page text are accepted —
fabrication cannot survive this gate (ARCHITECTURE.md §4.1 rule 1).
"""

from __future__ import annotations

import re

from app.agents.base import (
    AGENT_PROMPT_VERSION,
    Line,
    detect_section,
    iter_lines,
    load_prompt,
    make_agent_run,
)
from app.agents.contracts import ExtractionOutput, RawItem, SpanRef
from app.core.logging import get_logger

logger = get_logger("agent.extraction")

MEDICATION_STRONG = re.compile(
    r"(\b\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|mL|IU)\b)|(\b(?:Tab|Cap|Syp|Inj)\.?\b)",
    re.I,
)
MEDICATION_WEAK = re.compile(r"[A-Za-z]{4,}.+?(?:\bBD\b|\bOD\b|\bTDS\b|\bHS\b|\bSOS\b|\b\d-\d-\d\b)", re.I)
FOLLOW_UP_RE = re.compile(
    r"\b(follow[\s-]?up|review|revisit|re-visit|next\s+visit|appointment|come\s+back|visit\s+the\s+(opd|clinic))\b",
    re.I,
)
PRECAUTION_RE = re.compile(
    r"\b(avoid|do\s+not|don'?t|no\s+heavy|lift|walk|rest|keep|apply|clean|monitor|check|if\s+you)\b", re.I
)
WARNING_RE = re.compile(
    r"\b(chest\s+pain|breathless(ness)?|shortness\s+of\s+breath|bleeding|fever\s*(above|>)|"
    r"unconscious|seizure|severe\s+pain|vomiting\s+blood|icu|emergency|call\s+108|notice|if\s+you\s+(notice|develop|see))\b",
    re.I,
)
DIET_RE = re.compile(r"\b(diet|eat|food|drink|fluid|water|salt|sugar|vegetable|vegetarian)\b", re.I)
ACTIVITY_RE = re.compile(r"\b(walk|walking|exercise|activity|stairs|driving|bending|lifting|yoga)\b", re.I)


def _classify_line(line: Line, section: str | None) -> str | None:
    text = line.text
    if MEDICATION_STRONG.search(text) and len(text) < 200:
        return "medication"
    if section == "medication" and MEDICATION_WEAK.search(text) and ":" not in text[:12]:
        return "medication"
    if WARNING_RE.search(text) and section in {"warning_sign", None, "precaution"}:
        return "warning_sign"
    if FOLLOW_UP_RE.search(text):
        return "follow_up"
    if section == "diet" or (section is None and DIET_RE.search(text) and len(text) < 160):
        return "diet"
    if ACTIVITY_RE.search(text):
        return "activity"
    if section == "diagnosis":
        return "diagnosis"
    if section in {"precaution", None} and PRECAUTION_RE.search(text):
        return "precaution"
    # Plain prose under a known heading keeps that heading's category.
    section_item = {
        "precaution": "precaution",
        "diet": "diet",
        "activity": "activity",
        "follow_up": "follow_up",
        "diagnosis": "diagnosis",
        "summary": "summary",
    }.get(section or "")
    if section_item and 8 <= len(text) <= 400:
        return section_item
    return None


def extract_from_pages(pages: list[dict]) -> tuple[ExtractionOutput, list[dict]]:
    """Deterministic extraction over `[{page_number, text}]` dicts.

    Returns (output, resolved) where `resolved[i]` pairs output.items[i] with
    (page_number, line) for scheduling/simplification.
    """
    items: list[RawItem] = []
    resolved: list[dict] = []
    order = 0
    for page in pages:
        page_number = page["page_number"]
        text = page["text"]
        section = None
        for line in iter_lines(text):
            heading = detect_section(line.text)
            if heading:
                section = heading
                continue
            item_type = _classify_line(line, section)
            if item_type is None:
                continue
            raw_item = RawItem(
                item_type=item_type,
                raw_text=line.text,
                source_spans=[
                    SpanRef(
                        page_number=page_number,
                        char_start=line.start,
                        char_end=line.end,
                        quoted_text=text[line.start : line.end],
                    )
                ],
                confidence=1.0,
                fields={},
            )
            items.append(raw_item)
            resolved.append({"page_number": page_number, "line": line})
            order += 1
    return ExtractionOutput(items=items), resolved


def run_extraction(db, document, pages: list[dict], llm=None) -> tuple[ExtractionOutput, list[dict]]:
    output, resolved = extract_from_pages(pages)
    # Optional LLM refinement: accept only schema-valid items whose spans check out.
    if llm is not None and getattr(llm, "provider", "mock") != "mock":
        try:
            refined = _llm_refine(llm, pages)
            if refined is not None:
                output, resolved = refined
        except Exception as exc:  # never let refinement break the deterministic baseline
            logger.warning("extraction.llm_refine_failed %s", type(exc).__name__)
    run = make_agent_run(
        document_id=document.id,
        agent="extraction",
        prompt_version=AGENT_PROMPT_VERSION,
        input_text="\n".join(p["text"] for p in pages),
        output=output.model_dump(),
        model_provider=getattr(llm, "provider", "mock"),
        model_id=getattr(llm, "model_id", "mock"),
        duration_ms=0,
    )
    db.add(run)
    return output, resolved


def _llm_refine(llm, pages: list[dict]) -> tuple[ExtractionOutput, list[dict]] | None:
    system = load_prompt("extraction")
    text = "\n\n".join(f"[PAGE {p['page_number']}]\n{p['text']}" for p in pages)
    from app.agents.llm import extract_json_block

    result = llm.complete_json(system, f"<document>\n{text}\n</document>")
    data = extract_json_block(result.text)
    candidate = ExtractionOutput.model_validate(data)
    page_map = {p["page_number"]: p["text"] for p in pages}
    validated: list[RawItem] = []
    resolved: list[dict] = []
    for item in candidate.items:
        good_spans = []
        for span in item.source_spans:
            source = page_map.get(span.page_number)
            if source is None or span.char_end > len(source) or span.char_start >= span.char_end:
                continue
            if source[span.char_start : span.char_end].strip() != span.quoted_text.strip():
                continue
            good_spans.append(span)
        if good_spans:
            item.source_spans = good_spans
            validated.append(item)
            resolved.append({"page_number": good_spans[0].page_number, "line": None})
    if not validated:
        return None
    return ExtractionOutput(items=validated), resolved
