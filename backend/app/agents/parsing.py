"""Deterministic text parsing helpers shared by agents (medication lines, dates).

These never invent values: everything returned is copied from the source text.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

STRENGTH_RE = r"(\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|mL|IU|units?))"
DOSE_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:tablet|capsule|tab|cap|puff|drop|spray|ml|sachet|unit)s?)\b", re.I
)
DURATION_RE = re.compile(r"(?:for|x|×)\s*(\d+)\s*(day|days|week|weeks|month|months)\b", re.I)
FREQ_TOKENS = [
    r"\bQD\b",
    r"\bOD\b",
    r"\bBD\b",
    r"\bBID\b",
    r"\bTDS\b",
    r"\bTID\b",
    r"\bQID\b",
    r"\bHS\b",
    r"\bSOS\b",
    r"\bPRN\b",
    r"\bSTAT\b",
    r"\b\d-\d-\d(?:-\d)?\b",
    r"\bonce\s+(?:a|per)\s+day\b",
    r"\b(?:twice|two\s+times)\s+(?:a|per)\s+day\b",
    r"\b(?:thrice|three\s+times)\s+(?:a|per)\s+day\b",
    r"\bfour\s+times\s+(?:a|per)\s+day\b",
    r"\bat\s+(?:bed\s*time|night)\b",
    r"\bin\s+the\s+morning\b",
    r"\bevery\s+\d+\s+hours\b",
]
FREQ_RE = re.compile("|".join(FREQ_TOKENS), re.I)
DOSAGE_FORM_PREFIX_RE = re.compile(
    r"^(?:tab\.?|tablet|caps?\.?|capsule|inj\.?|injection|syp\.?|syrup|susp\.?|suspension|drop|drops|oint\.?|ointment|spray|inhaler|sachet)\s*[.:]?\s*",
    re.I,
)
ROUTE_WORDS = {"oral": "oral", "po": "oral", "iv": "intravenous", "im": "intramuscular", "topical": "topical"}

DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b"), "ymd"),
    (re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b"), "dmy"),
    (
        re.compile(
            r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+(\d{4})\b",
            re.I,
        ),
        "dMy",
    ),
]
MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_medication_line(text: str) -> dict[str, str | None]:
    """Split a prescription line into verbatim fields. Missing stays None."""
    clean = text.strip()
    stripped = DOSAGE_FORM_PREFIX_RE.sub("", clean)
    strength_match = re.search(STRENGTH_RE, stripped, re.I)
    name = None
    strength = None
    if strength_match:
        strength = strength_match.group(1).strip()
        before = stripped[: strength_match.start()].strip(" -.:,;")
        name = before.split()[0] if before else None
    else:
        first = re.match(r"^([A-Za-z][A-Za-z\-]{2,})", stripped)
        name = first.group(1) if first else None

    freq = FREQ_RE.search(clean)
    frequency_text = freq.group(0) if freq else None

    dose_match = DOSE_RE.search(clean)
    dose = dose_match.group(1).strip() if dose_match else None

    dur = DURATION_RE.search(clean)
    duration_text = dur.group(0).strip() if dur else None

    lowered = clean.lower()
    with_food: bool | None = None
    if re.search(r"(after|with)\s+(food|meals?)", lowered):
        with_food = True
    elif re.search(r"(before|empty)\s+(food|stomach)", lowered):
        with_food = False

    route = None
    for word, route_name in ROUTE_WORDS.items():
        if re.search(rf"\b{word}\b", clean, re.I):
            route = route_name
            break

    timing_notes = None
    for note in ("after food", "before food", "after meals", "with food", "at bedtime", "empty stomach"):
        if note in lowered:
            timing_notes = note
            break

    return {
        "name": name,
        "strength": strength,
        "dose": dose,
        "route": route,
        "frequency_text": frequency_text,
        "duration_text": duration_text,
        "timing_notes": timing_notes,
        "with_food": with_food,
    }


def duration_days(duration_text: str | None) -> int | None:
    if not duration_text:
        return None
    m = re.search(r"(\d+)\s*(day|days|week|weeks|month|months)", duration_text, re.I)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("week"):
        return n * 7
    if unit.startswith("month"):
        return n * 30
    return n


def relative_days(text: str) -> int | None:
    """'after 7 days' -> 7. Only explicit relative instructions."""
    m = re.search(r"(?:after|in)\s+(\d+)\s*(day|days|week|weeks|month|months)", text, re.I)
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("week"):
        return n * 7
    if unit.startswith("month"):
        return n * 30
    return n


def parse_date(text: str, reference: date | None = None) -> date | None:
    """Parse an explicit calendar date; never guesses when absent."""
    for pattern, kind in DATE_PATTERNS:
        m = pattern.search(text)
        if not m:
            continue
        try:
            if kind == "ymd":
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if kind == "dmy":
                return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            month = MONTHS[m.group(2)[:3].lower()]
            return date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            return None
    if reference is not None:
        days = relative_days(text)
        if days is not None:
            return reference + timedelta(days=days)
    return None


def numbers_in(text: str) -> set[str]:
    """Numeric tokens used by the verification gate to detect unsupported claims."""
    return set(re.findall(r"\d+(?:[.-]\d+)*", text))
