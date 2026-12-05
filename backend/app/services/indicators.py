"""Analytics for the impact page — computed from the patient's own document.
No PHI leaves the endpoint; values are aggregated counts."""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.db.models import DischargeDocument, ExtractedItem, ReviewFlag

DRUG_SUFFIXES = ("cillin", "mycin", "olol", "pril", "sartan", "statin", "azole", "dipine", "formin", "etine")


def jargon_terms(document: DischargeDocument, items: list[ExtractedItem]) -> list[str]:
    """Count medical jargon terms in the source text vs plain-language rewrite."""
    raw = " ".join(i.raw_text for i in items)
    simple = " ".join(i.simplified_text or "" for i in items)
    long_words = set(re.findall(r"\b[A-Za-z]{10,}\b", raw))
    glossed = [w for w in long_words if w.lower() not in simple.lower()]
    acronyms = set(re.findall(r"\b[A-Z]{2,6}\b", raw))
    return sorted(glossed)[:10] + sorted(a for a in acronyms if a.lower() not in simple.lower())[:6]


def medication_completeness(items: list[ExtractedItem]) -> dict:
    meds = [i for i in items if i.item_type == "medication"]
    total_fields = 0
    filled_fields = 0
    for item in meds:
        med = item.medication
        if med is None:
            continue
        for value in (med.name, med.dose or med.strength, med.frequency_text, med.duration_text):
            total_fields += 1
            if value:
                filled_fields += 1
    percent = round(100 * filled_fields / total_fields) if total_fields else 100
    return {"medications": len(meds), "fields_filled_percent": percent}


def compute_impact(db: Session, document: DischargeDocument, items: list[ExtractedItem]) -> dict:
    jargon = jargon_terms(document, items)
    completeness = medication_completeness(items)
    open_flags = (
        db.query(ReviewFlag)
        .filter(ReviewFlag.document_id == document.id, ReviewFlag.status == "open")
        .count()
    )
    verified = sum(1 for i in items if i.status in {"verified", "corrected"})
    with_spans = sum(1 for i in items if i.spans)
    return {
        "total_items": len(items),
        "verified_items": verified,
        "traceable_items": with_spans,
        "open_flags": open_flags,
        "jargon_terms": jargon,
        "jargon_count": len(jargon),
        "medication": completeness,
        "simplification_coverage": round(100 * sum(1 for i in items if i.simplified_text) / len(items)) if items else 0,
    }
