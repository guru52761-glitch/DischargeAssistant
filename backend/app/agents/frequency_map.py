"""Documented frequency → time-slot rules (CONTRIBUTING.md §2).

Every schedule slot records which rule produced it (`mapping_rule`), so a
normalization can always be traced. Unknown notation produces **no** schedule —
it is flagged, never guessed.
"""

from __future__ import annotations

import re

# Default slot clock times (configurable through the patient's routine later).
SLOT_TIMES: dict[str, str] = {
    "morning": "08:00",
    "afternoon": "14:00",
    "evening": "18:00",
    "night": "21:00",
}

# Named rules. Keys are normalized tokens (upper-case, hyphens removed).
NAMED_RULES: dict[str, list[str]] = {
    "OD": ["morning"],
    "QD": ["morning"],
    "1-0-0": ["morning"],
    "BD": ["morning", "night"],
    "BID": ["morning", "night"],
    "1-0-1": ["morning", "night"],
    "TDS": ["morning", "afternoon", "night"],
    "TID": ["morning", "afternoon", "night"],
    "1-1-1": ["morning", "afternoon", "night"],
    "QID": ["morning", "afternoon", "evening", "night"],
    "1-1-1-1": ["morning", "afternoon", "evening", "night"],
    "HS": ["night"],
    "0-0-1": ["night"],
    "SOS": [],
    "PRN": [],
    "STAT": ["morning"],
}

# Common frequency phrases written out in full.
PHRASE_RULES: list[tuple[re.Pattern[str], str, list[str]]] = [
    (re.compile(r"\bonce\s+(a|per)\s+day\b|\bonce\s+daily\b", re.I), "OD", ["morning"]),
    (
        re.compile(r"\b(twice|two\s+times)\s+(a|per)\s+day\b|\btwice\s+daily\b|\b2\s+times\s+daily\b", re.I),
        "BD",
        ["morning", "night"],
    ),
    (
        re.compile(
            r"\b(thrice|three\s+times)\s+(a|per)\s+day\b|\bthrice\s+daily\b|\b3\s+times\s+daily\b",
            re.I,
        ),
        "TDS",
        ["morning", "afternoon", "night"],
    ),
    (
        re.compile(r"\bfour\s+times\s+(a|per)\s+day\b|\b4\s+times\s+daily\b", re.I),
        "QID",
        ["morning", "afternoon", "evening", "night"],
    ),
    (re.compile(r"\bat\s+(bed\s*time|night)\b", re.I), "HS", ["night"]),
    (re.compile(r"\bin\s+the\s+morning\b", re.I), "OD", ["morning"]),
    (re.compile(r"\bevery\s+(\d+)\s+hours\b", re.I), "CUSTOM", []),
]

# "1-0-1" style numeric notation.
NUMERIC_SLOT_NOTATION = re.compile(r"^(\d)-(\d)-(\d)(?:-(\d))?$")


def normalize_token(text: str) -> str:
    return re.sub(r"\s+", "", text.strip().upper())


def map_frequency(frequency_text: str | None) -> tuple[str | None, list[str], str | None]:
    """Return (frequency_code, slot_labels, rule_name).

    Returns (None, [], None) when the notation is not covered by a documented
    rule — callers must flag it as `ambiguous` instead of inventing times.
    """
    if not frequency_text:
        return None, [], None
    text = frequency_text.strip()

    # Numeric notation, e.g. "1-0-1".
    m = NUMERIC_SLOT_NOTATION.match(text.replace(" ", ""))
    if m:
        doses = [int(g) for g in m.groups() if g is not None]
        labels = ["morning", "afternoon", "night", "night"][: len(doses)]
        slots = [label for label, n in zip(labels, doses, strict=False) if n > 0]
        code = "-".join(str(d) for d in doses)
        return code, slots, f"numeric:{code}"

    token = normalize_token(text)
    if token in NAMED_RULES:
        return token, list(NAMED_RULES[token]), f"named:{token}"

    for pattern, code, slots in PHRASE_RULES:
        if pattern.search(text):
            if not slots:  # CUSTOM every-N-hours: no documented clock mapping
                return None, [], None
            return code, list(slots), f"phrase:{code}"
    return None, [], None


def slot_time(slot_label: str) -> str:
    return SLOT_TIMES.get(slot_label, "08:00")


def is_prn(frequency_code: str | None) -> bool:
    return (frequency_code or "").upper() in {"SOS", "PRN"}
