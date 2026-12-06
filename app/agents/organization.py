"""Agent 2 — Organization Agent.

Normalizes extracted items into medications, follow-ups and instructions. Never invents
unstated fields. Daily medication times are ALWAYS derived by the documented, deterministic
frequency map (frequency_map.py), never by the LLM.
"""

from __future__ import annotations

import re
from datetime import date, time

from pydantic import ValidationError

from app.agents.base import LLMClient, load_prompt
from app.agents.contracts import (
    ExtractionOutput,
    OrganizationOutput,
    OrganizedFollowUp,
    OrganizedInstruction,
    OrganizedMedication,
    ScheduleSlotDraft,
)
from app.agents.frequency_map import map_frequency_to_schedule
from app.agents.text_utils import find_date

_MED_STRENGTH_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:mg|mcg|µg|g|ml|iu|units?)(?:\s*/\s*\d*\s*(?:ml|g))?)(?![a-z])", re.I)
_MED_DOSE_RE = re.compile(
    r"\b((?:\d+(?:\.\d+)?|half|one|two|1/2|½)\s*(?:tablets?|tabs?|capsules?|caps?|drops?|puffs?|sachets?|teaspoons?|tsp|ml))\b",
    re.I,
)
_MED_FREQ_RE = re.compile(
    r"\b(OD|BD|BID|TDS|TID|QID|HS|SOS|PRN|Q8H|Q12H|"
    r"ONCE\s+(?:A\s+)?DAILY|TWICE\s+(?:A\s+)?DAILY|THRICE\s+DAILY|"
    r"(?:ONCE|TWICE|THREE\s+TIMES|FOUR\s+TIMES)\s+A\s+DAY|EVERY\s+(?:8|12)\s+HOURS|"
    r"AT\s+BEDTIME|AT\s+NIGHT|AS\s+NEEDED|AS\s+REQUIRED|WHEN\s+REQUIRED|"
    r"[01]\s*[-–]\s*[01]\s*[-–]\s*[01])\b",
    re.I,
)
_MED_DUR_RE = re.compile(r"\b(?:for|x|×)\s*(\d+)\s*(days?|weeks?|months?)\b", re.I)
_FORM_PREFIX_RE = re.compile(
    r"^(?:\d+[.)]\s*|rx\s*:?\s*|medications?\s*:?\s*|tab(?:let)?s?\.?\s+|cap(?:sule)?s?\.?\s+|"
    r"syp\.?\s+|syrup\s+|inj(?:ection)?\.?\s+|oint(?:ment)?\.?\s+|drops?\s+)+",
    re.I,
)
_ROUTE_RE = re.compile(r"\b(tab|tablet|cap|capsule|syrup|syp|oral|orally|by mouth)\b", re.I)
_REL_RE = re.compile(
    r"\b((?:after|in|within)\s+(?:\d+|one|two|three|four|a)\s+(?:days?|weeks?|months?))\b", re.I
)
_WITH_WHOM_RE = re.compile(r"\b(Dr\.?\s+[A-Z][\w.]*(?:\s+[A-Z][\w.]*)?)")
_LOCATION_RE = re.compile(
    r"\b(?:in|at)\s+((?:the\s+)?[A-Z][\w&]*(?:\s+[A-Z][\w&]*)*\s+(?:OPD|Clinic|Department|Dept\.?|Hospital|Ward))\b"
)
_TIME_RE = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", re.I)
_EMERGENCY_RE = re.compile(
    r"\b(emergency|chest pain|shortness of breath|breathless|difficulty breathing|unconscious|faint|"
    r"seizure|fits|severe bleeding|108|112|911|immediately|right away|at once)\b",
    re.I,
)


def _schedule(frequency_text: str | None) -> tuple[str | None, list[ScheduleSlotDraft]]:
    code, slots = map_frequency_to_schedule(frequency_text)
    return code, [
        ScheduleSlotDraft(time_of_day=s.time_of_day, slot_label=s.slot_label, mapping_rule=s.mapping_rule)
        for s in slots
    ]


def _rules_medication(temp_id: str, txt: str) -> OrganizedMedication:
    cleaned = _FORM_PREFIX_RE.sub("", txt).strip()
    strength_m = _MED_STRENGTH_RE.search(cleaned)
    dose_m = _MED_DOSE_RE.search(cleaned)
    freq_m = _MED_FREQ_RE.search(cleaned)
    dur_m = _MED_DUR_RE.search(cleaned)

    # Drug name = leading words before the first strength / dose / frequency token
    cut = len(cleaned)
    for m in (strength_m, dose_m, freq_m, dur_m):
        if m:
            cut = min(cut, m.start())
    name_part = cleaned[:cut].strip(" -:,()")
    if not name_part:
        name_part = cleaned.split()[0] if cleaned.split() else txt

    freq_text = re.sub(r"\s+", " ", freq_m.group(1)) if freq_m else None
    freq_code, slots = _schedule(freq_text)

    dur_text = dur_m.group(0) if dur_m else None
    dur_days: int | None = None
    if dur_m:
        n = int(dur_m.group(1))
        unit = dur_m.group(2).lower()
        if unit.startswith("day"):
            dur_days = n
        elif unit.startswith("week"):
            dur_days = n * 7

    with_food: bool | None = None
    timing_notes: str | None = None
    m_after = re.search(r"\b(after\s+(?:food|meals?|breakfast|lunch|dinner))\b", cleaned, re.I)
    m_before = re.search(r"\b(before\s+(?:food|meals?|breakfast|lunch|dinner)|empty\s+stomach)\b", cleaned, re.I)
    if m_after:
        with_food, timing_notes = True, m_after.group(1)
    elif m_before:
        with_food, timing_notes = False, m_before.group(1)

    return OrganizedMedication(
        temp_id=temp_id,
        name=name_part,
        strength=strength_m.group(1) if strength_m else None,
        dose=dose_m.group(1) if dose_m else None,
        route="oral" if _ROUTE_RE.search(txt) else None,
        frequency_text=freq_text,
        frequency_code=freq_code,
        timing_notes=timing_notes,
        with_food=with_food,
        duration_text=dur_text,
        duration_days=dur_days,
        schedules=slots,
    )


def _rules_follow_up(temp_id: str, txt: str) -> OrganizedFollowUp:
    sched_dt, _ambiguous = find_date(txt)
    rel_m = _REL_RE.search(txt)
    who_m = _WITH_WHOM_RE.search(txt)
    loc_m = _LOCATION_RE.search(txt)
    t_m = _TIME_RE.search(txt)
    sched_time: time | None = None
    if t_m:
        hour = int(t_m.group(1)) % 12 + (12 if t_m.group(3).lower() == "pm" else 0)
        minute = int(t_m.group(2) or 0)
        if hour < 24 and minute < 60:
            sched_time = time(hour, minute)
    purpose = re.sub(
        r"^(?:follow[- ]?up(?:\s+(?:plan|visits?|appointments?))?|review|appointments?|next\s+visit)\s*[:\-–]?\s*",
        "",
        txt,
        flags=re.I,
    ).strip()
    return OrganizedFollowUp(
        temp_id=temp_id,
        with_whom=who_m.group(1) if who_m else None,
        scheduled_date=sched_dt,
        scheduled_time=sched_time,
        relative_text=rel_m.group(1) if rel_m else None,
        location=loc_m.group(1) if loc_m else None,
        purpose=purpose or None,
    )


def _rules_instruction(temp_id: str, item_type: str, txt: str) -> OrganizedInstruction:
    urgency = None
    if item_type == "warning_sign":
        urgency = "emergency" if _EMERGENCY_RE.search(txt) else "contact_doctor"
    category = item_type if item_type in {
        "diagnosis", "summary", "precaution", "warning_sign", "diet", "activity", "other"
    } else "other"
    return OrganizedInstruction(temp_id=temp_id, category=category, urgency=urgency)  # type: ignore[arg-type]


def _rules_organize(extraction: ExtractionOutput) -> OrganizationOutput:
    meds: list[OrganizedMedication] = []
    follow_ups: list[OrganizedFollowUp] = []
    instructions: list[OrganizedInstruction] = []
    for item in extraction.items:
        if item.item_type == "medication":
            meds.append(_rules_medication(item.temp_id, item.raw_text))
        elif item.item_type == "follow_up":
            follow_ups.append(_rules_follow_up(item.temp_id, item.raw_text))
        else:
            instructions.append(_rules_instruction(item.temp_id, item.item_type, item.raw_text))
    return OrganizationOutput(medications=meds, follow_ups=follow_ups, instructions=instructions)


def _str_or_none(v: object) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _merge_llm(extraction: ExtractionOutput, raw: dict, rules: OrganizationOutput) -> OrganizationOutput:
    """Use LLM-structured fields where valid; fall back to rules per item."""
    types = {it.temp_id: it.item_type for it in extraction.items}
    llm_meds = {str(m.get("temp_id")): m for m in raw.get("medications") or [] if isinstance(m, dict)}
    llm_fus = {str(f.get("temp_id")): f for f in raw.get("follow_ups") or [] if isinstance(f, dict)}
    llm_inst = {str(i.get("temp_id")): i for i in raw.get("instructions") or [] if isinstance(i, dict)}

    meds: list[OrganizedMedication] = []
    for rm in rules.medications:
        lm = llm_meds.get(rm.temp_id)
        if not lm or not _str_or_none(lm.get("name")):
            meds.append(rm)
            continue
        freq_text = _str_or_none(lm.get("frequency_text"))
        code, slots = _schedule(freq_text)
        dur_days = lm.get("duration_days")
        meds.append(
            OrganizedMedication(
                temp_id=rm.temp_id,
                name=_str_or_none(lm.get("name")) or rm.name,
                strength=_str_or_none(lm.get("strength")),
                dose=_str_or_none(lm.get("dose")),
                route=_str_or_none(lm.get("route")),
                frequency_text=freq_text,
                frequency_code=code,
                timing_notes=_str_or_none(lm.get("timing_notes")),
                with_food=lm.get("with_food") if isinstance(lm.get("with_food"), bool) else None,
                duration_text=_str_or_none(lm.get("duration_text")),
                duration_days=dur_days if isinstance(dur_days, int) and 0 < dur_days < 3650 else None,
                schedules=slots,
            )
        )

    fus: list[OrganizedFollowUp] = []
    for rf in rules.follow_ups:
        lf = llm_fus.get(rf.temp_id)
        if not lf:
            fus.append(rf)
            continue
        sched_date = None
        if _str_or_none(lf.get("scheduled_date")):
            try:
                sched_date = date.fromisoformat(str(lf["scheduled_date"])[:10])
            except ValueError:
                sched_date = None
        sched_time = None
        if _str_or_none(lf.get("scheduled_time")):
            try:
                sched_time = time.fromisoformat(str(lf["scheduled_time"])[:5])
            except ValueError:
                sched_time = None
        fus.append(
            OrganizedFollowUp(
                temp_id=rf.temp_id,
                with_whom=_str_or_none(lf.get("with_whom")),
                scheduled_date=sched_date,
                scheduled_time=sched_time,
                relative_text=_str_or_none(lf.get("relative_text")),
                location=_str_or_none(lf.get("location")),
                purpose=_str_or_none(lf.get("purpose")) or rf.purpose,
            )
        )

    insts: list[OrganizedInstruction] = []
    for ri in rules.instructions:
        li = llm_inst.get(ri.temp_id)
        urgency = ri.urgency
        if li and types.get(ri.temp_id) == "warning_sign" and li.get("urgency") in {"contact_doctor", "emergency"}:
            # Escalate only (never downgrade an emergency detected by rules)
            urgency = "emergency" if "emergency" in (li.get("urgency"), ri.urgency) else li.get("urgency")
        insts.append(OrganizedInstruction(temp_id=ri.temp_id, category=ri.category, urgency=urgency))  # type: ignore[arg-type]

    return OrganizationOutput(medications=meds, follow_ups=fus, instructions=insts)


def run_organization_agent(
    extraction: ExtractionOutput,
    llm: LLMClient | None = None,
) -> tuple[OrganizationOutput, str]:
    """Run Agent 2 (Organization Agent). Never invents unstated fields."""
    client = llm or LLMClient()
    rules = _rules_organize(extraction)
    if client.is_live and extraction.items:
        prompt_text, prompt_version = load_prompt("organization", "v2")
        raw = client.try_complete_json(
            prompt_text,
            {"items": [{"temp_id": it.temp_id, "item_type": it.item_type, "raw_text": it.raw_text} for it in extraction.items]},
        )
        if raw is not None:
            try:
                out = _merge_llm(extraction, raw, rules)
                client.last_engine = "llm"
                return out, prompt_version
            except (ValidationError, ValueError, TypeError):
                client.errors.append("OrganizationParseError")
    client.last_engine = "rules"
    _, prompt_version = load_prompt("organization", "v1")
    return rules, f"{prompt_version}+rules"
