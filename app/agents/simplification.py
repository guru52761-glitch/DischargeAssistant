"""Agent 3 — Simplification Agent.

Rewrites items in plain language while keeping every name, number, dose, frequency,
duration and caveat. The Verification Gate re-checks numeric grounding afterwards.
"""

from __future__ import annotations

import re

from pydantic import ValidationError

from app.agents.base import LLMClient, load_prompt
from app.agents.contracts import (
    ExtractionOutput,
    OrganizationOutput,
    SimplificationOutput,
    SimplifiedItem,
)

# Short plain-language glosses added in brackets after common medical terms.
GLOSSARY: dict[str, str] = {
    "hypertension": "high blood pressure",
    "diabetes mellitus": "high blood sugar",
    "myocardial infarction": "heart attack",
    "mi": "heart attack",
    "pneumonia": "lung infection",
    "community-acquired pneumonia": "lung infection caught outside hospital",
    "copd": "long-term lung disease",
    "uti": "urine infection",
    "urinary tract infection": "urine infection",
    "gastroenteritis": "stomach and gut infection",
    "dyspnea": "shortness of breath",
    "dyspnoea": "shortness of breath",
    "edema": "swelling",
    "oedema": "swelling",
    "febrile": "having a fever",
    "afebrile": "no fever",
    "opd": "outpatient clinic",
    "cbc": "blood count test",
    "ecg": "heart tracing test",
    "anemia": "low blood count",
    "anaemia": "low blood count",
    "iv": "through a drip in the vein",
    "nsaids": "pain killers like ibuprofen",
    "ambulate": "walk",
    "ambulation": "walking",
    "sutures": "stitches",
    "hemoglobin": "blood protein that carries oxygen",
    "haemoglobin": "blood protein that carries oxygen",
}
_GLOSS_RE = re.compile(
    r"\b(" + "|".join(sorted((re.escape(k) for k in GLOSSARY), key=len, reverse=True)) + r")\b(?!\s*\()",
    re.I,
)
_SLOT_ORDER = ["morning", "afternoon", "evening", "night"]


def explain_terms(text: str) -> str:
    seen: set[str] = set()

    def _sub(m: re.Match[str]) -> str:
        key = m.group(1).lower()
        if key in seen:
            return m.group(0)
        seen.add(key)
        return f"{m.group(0)} ({GLOSSARY[key]})"

    return _GLOSS_RE.sub(_sub, text)


def jargon_terms(text: str) -> list[str]:
    return sorted({m.group(1).lower() for m in _GLOSS_RE.finditer(text)})


def _strip_label(text: str, label_re: str) -> str:
    return re.sub(rf"^(?:{label_re})\s*[:\-–]?\s*", "", text, flags=re.I).strip()


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


_FORM_WORDS_RE = re.compile(
    r"^(?:\d+[.)]\s*)?(?:tab(?:let)?s?\.?|cap(?:sule)?s?\.?|syp\.?|syrup|inj(?:ection)?\.?|oint(?:ment)?\.?|drops?)\s+",
    re.I,
)


def _medication_leftover(raw_text: str, med) -> str:
    """Words of the source line not captured by any structured field (caveats, notes)."""
    rest = _FORM_WORDS_RE.sub("", raw_text.strip())
    for value in (med.name, med.strength, med.dose, med.frequency_text, med.timing_notes, med.duration_text):
        if value:
            rest = re.sub(re.escape(value), " ", rest, count=1, flags=re.I)
    rest = re.sub(r"\s+", " ", rest).strip(" ,;:-–.")
    return rest if re.search(r"[A-Za-z]{2,}", rest) else ""


def _rules_simplify(extraction: ExtractionOutput, organization: OrganizationOutput) -> dict[str, str]:
    med_by_id = {m.temp_id: m for m in organization.medications}
    out: dict[str, str] = {}
    for item in extraction.items:
        if item.item_type == "medication" and item.temp_id in med_by_id:
            m = med_by_id[item.temp_id]
            head = m.name + (f" {m.strength}" if m.strength else "")
            parts = [head]
            if m.dose:
                parts.append(f"take {m.dose}")
            if m.schedules:
                labels = sorted({s.slot_label for s in m.schedules}, key=lambda x: _SLOT_ORDER.index(x) if x in _SLOT_ORDER else 9)
                when = labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " and " + labels[-1]
                parts.append(f"in the {when}" + (f" ({m.frequency_text})" if m.frequency_text else ""))
            elif m.frequency_code == "PRN" and m.frequency_text:
                parts.append(f"only when needed ({m.frequency_text})")
            elif m.frequency_text:
                parts.append(f"({m.frequency_text})")
            if m.timing_notes:
                parts.append(m.timing_notes)
            if m.duration_text:
                parts.append(m.duration_text)
            extra = _medication_leftover(item.raw_text, m)
            if extra:
                parts.append(extra)  # keep caveats such as "for fever above 100 F" or "continue"
            text = parts[0] + (": " + ", ".join(parts[1:]) if len(parts) > 1 else "")
        elif item.item_type == "warning_sign":
            cleaned = _strip_label(item.raw_text, r"warning\s*signs?|red\s*flags?|danger\s*signs?|emergency\s*signs?")
            if re.match(r"^(?:return|contact|call|go|seek|come|visit|rush|inform|report)\b", cleaned, re.I):
                text = explain_terms(cleaned)
            else:
                text = f"Get medical help right away if you notice: {explain_terms(cleaned)}"
        elif item.item_type == "follow_up":
            cleaned = _strip_label(item.raw_text, r"follow[- ]?up(?:\s+(?:plan|visits?|appointments?))?|appointments?|next\s+visit")
            text = f"Your next visit: {explain_terms(cleaned)}"
        elif item.item_type == "diagnosis":
            cleaned = _strip_label(item.raw_text, r"(?:final\s+|primary\s+|discharge\s+|provisional\s+)?diagnos[ie]s")
            text = f"You were treated for: {explain_terms(cleaned)}"
        else:
            cleaned = _strip_label(
                item.raw_text,
                r"(?:brief\s+|clinical\s+)?summary|hospital\s+course|precautions?|(?:discharge\s+)?advice|instructions|"
                r"diet(?:ary)?(?:\s+advice)?|activity|activities",
            )
            text = explain_terms(cleaned or item.raw_text)
        out[item.temp_id] = _sentence(text)
    return out


def run_simplification_agent(
    extraction: ExtractionOutput,
    organization: OrganizationOutput,
    llm: LLMClient | None = None,
) -> tuple[SimplificationOutput, str]:
    """Run Agent 3 (Simplification Agent). Preserves all numbers, doses, and caveats."""
    client = llm or LLMClient()
    rules = _rules_simplify(extraction, organization)

    if client.is_live and extraction.items:
        prompt_text, prompt_version = load_prompt("simplification", "v2")
        med_by_id = {m.temp_id: m.model_dump(mode="json", exclude={"schedules"}) for m in organization.medications}
        fu_by_id = {f.temp_id: f.model_dump(mode="json") for f in organization.follow_ups}
        raw = client.try_complete_json(
            prompt_text,
            {
                "items": [
                    {
                        "temp_id": it.temp_id,
                        "item_type": it.item_type,
                        "raw_text": it.raw_text,
                        "structured": med_by_id.get(it.temp_id) or fu_by_id.get(it.temp_id),
                    }
                    for it in extraction.items
                ]
            },
        )
        if raw is not None:
            try:
                llm_map = {
                    str(x.get("temp_id")): str(x.get("simplified_text") or "").strip()
                    for x in raw.get("items") or []
                    if isinstance(x, dict)
                }
                items = [
                    SimplifiedItem(temp_id=it.temp_id, simplified_text=llm_map.get(it.temp_id) or rules[it.temp_id])
                    for it in extraction.items
                ]
                client.last_engine = "llm"
                return SimplificationOutput(items=items), prompt_version
            except (ValidationError, ValueError, TypeError, KeyError):
                client.errors.append("SimplificationParseError")

    client.last_engine = "rules"
    _, prompt_version = load_prompt("simplification", "v1")
    return (
        SimplificationOutput(items=[SimplifiedItem(temp_id=k, simplified_text=v) for k, v in rules.items()]),
        f"{prompt_version}+rules",
    )
