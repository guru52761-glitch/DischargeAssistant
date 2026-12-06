from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import time


@dataclass(frozen=True)
class ScheduleSlot:
    time_of_day: time
    slot_label: str
    mapping_rule: str


# Documented, deterministic frequency -> daily slot mappings.
# Never guesses unstated frequencies; returns [] if not matched.
_FREQUENCY_TABLE: dict[str, tuple[str, list[tuple[time, str]]]] = {
    "OD": ("freq_map.v1:OD->morning(08:00)", [(time(8, 0), "morning")]),
    "ONCE DAILY": ("freq_map.v1:ONCE_DAILY->morning(08:00)", [(time(8, 0), "morning")]),
    "BD": (
        "freq_map.v1:BD->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "BID": (
        "freq_map.v1:BID->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "TWICE DAILY": (
        "freq_map.v1:TWICE_DAILY->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "TDS": (
        "freq_map.v1:TDS->morning(08:00),afternoon(14:00),night(20:00)",
        [(time(8, 0), "morning"), (time(14, 0), "afternoon"), (time(20, 0), "night")],
    ),
    "TID": (
        "freq_map.v1:TID->morning(08:00),afternoon(14:00),night(20:00)",
        [(time(8, 0), "morning"), (time(14, 0), "afternoon"), (time(20, 0), "night")],
    ),
    "QID": (
        "freq_map.v1:QID->morning(08:00),afternoon(13:00),evening(18:00),night(22:00)",
        [
            (time(8, 0), "morning"),
            (time(13, 0), "afternoon"),
            (time(18, 0), "evening"),
            (time(22, 0), "night"),
        ],
    ),
    "HS": ("freq_map.v1:HS->night(21:00)", [(time(21, 0), "night")]),
    "AT BEDTIME": ("freq_map.v1:BEDTIME->night(21:00)", [(time(21, 0), "night")]),
    "AT NIGHT": ("freq_map.v1:AT_NIGHT->night(21:00)", [(time(21, 0), "night")]),
    "ONCE A DAY": ("freq_map.v1:ONCE_A_DAY->morning(08:00)", [(time(8, 0), "morning")]),
    "TWICE A DAY": (
        "freq_map.v1:TWICE_A_DAY->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "THREE TIMES A DAY": (
        "freq_map.v1:THREE_TIMES_A_DAY->morning(08:00),afternoon(14:00),night(20:00)",
        [(time(8, 0), "morning"), (time(14, 0), "afternoon"), (time(20, 0), "night")],
    ),
    "THRICE DAILY": (
        "freq_map.v1:THRICE_DAILY->morning(08:00),afternoon(14:00),night(20:00)",
        [(time(8, 0), "morning"), (time(14, 0), "afternoon"), (time(20, 0), "night")],
    ),
    "FOUR TIMES A DAY": (
        "freq_map.v1:FOUR_TIMES_A_DAY->morning(08:00),afternoon(13:00),evening(18:00),night(22:00)",
        [(time(8, 0), "morning"), (time(13, 0), "afternoon"), (time(18, 0), "evening"), (time(22, 0), "night")],
    ),
    "EVERY 12 HOURS": (
        "freq_map.v1:Q12H->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "Q12H": (
        "freq_map.v1:Q12H->morning(08:00),night(20:00)",
        [(time(8, 0), "morning"), (time(20, 0), "night")],
    ),
    "EVERY 8 HOURS": (
        "freq_map.v1:Q8H->morning(06:00),afternoon(14:00),night(22:00)",
        [(time(6, 0), "morning"), (time(14, 0), "afternoon"), (time(22, 0), "night")],
    ),
    "Q8H": (
        "freq_map.v1:Q8H->morning(06:00),afternoon(14:00),night(22:00)",
        [(time(6, 0), "morning"), (time(14, 0), "afternoon"), (time(22, 0), "night")],
    ),
}

# "As needed" medicines are correctly stated but have no fixed daily times.
PRN_RE = re.compile(r"\b(SOS|PRN|AS NEEDED|AS REQUIRED|WHEN REQUIRED|IF NEEDED|WHEN NEEDED)\b", re.I)

_BINARY_PATTERN = re.compile(r"\b([01])\s*[-–]\s*([01])\s*[-–]\s*([01])\b")


def map_frequency_to_schedule(frequency_text: str | None) -> tuple[str | None, list[ScheduleSlot]]:
    """Map stated frequency notation (e.g. BD, TDS, 1-0-1) to daily time slots."""
    if not frequency_text:
        return None, []

    cleaned = re.sub(r"\s+", " ", frequency_text.strip().upper())

    # Check 1-0-1 style notation
    m = _BINARY_PATTERN.search(cleaned)
    if m:
        morn, aft, night = int(m.group(1)), int(m.group(2)), int(m.group(3))
        code = f"{morn}-{aft}-{night}"
        rule = f"freq_map.v1:pattern({code})"
        slots: list[ScheduleSlot] = []
        if morn:
            slots.append(ScheduleSlot(time(8, 0), "morning", rule))
        if aft:
            slots.append(ScheduleSlot(time(14, 0), "afternoon", rule))
        if night:
            slots.append(ScheduleSlot(time(20, 0), "night", rule))
        return code, slots

    for token, (rule, slot_defs) in sorted(_FREQUENCY_TABLE.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(token)}\b", cleaned):
            return token.replace(" ", "_"), [
                ScheduleSlot(t, label, rule) for t, label in slot_defs
            ]

    if PRN_RE.search(cleaned):
        return "PRN", []

    return None, []
