"""Simplification Agent: plain-language explanation per item.

Default is a deterministic, conservative rewriting (drug names, doses and
numbers are preserved verbatim; jargon is glossed from a fixed dictionary). A
configured LLM can provide richer rewording; its output is still checked by the
Verification Gate for number drift and source grounding.
"""

from __future__ import annotations

import re

from app.agents.base import AGENT_PROMPT_VERSION, load_prompt, make_agent_run
from app.agents.contracts import SimplificationOutput, SimplifiedItem
from app.core.logging import get_logger
from app.db.models import ExtractedItem, Medication

logger = get_logger("agent.simplification")

GLOSSARY: dict[str, str] = {
    "hypertension": "high blood pressure",
    "diabetes mellitus": "diabetes (high sugar)",
    "t2dm": "type 2 diabetes (high sugar)",
    "dm": "diabetes",
    "htn": "high blood pressure",
    "cad": "a heart arteries problem",
    "ckd": "a kidney problem",
    "copd": "a lung problem",
    "uti": "a urine infection",
    "lrti": "a chest infection",
    "uri": "a throat/nose infection",
    "nsaid": "a painkiller",
    "iv": "through a vein (drip)",
    "po": "by mouth",
    "post": "after",
    "opd": "out-patient department (clinic)",
    "s/p": "after",
    "d/w": "discussed with",
    "adv": "advised",
    "bp": "blood pressure",
    "sao2": "oxygen level",
    "hba1c": "average sugar test",
    "usg": "ultrasound scan",
    "sutures": "stitches",
    "debridement": "wound cleaning",
}

PLAIN_PHRASES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bstart\s+as\s+directed\b", re.I), "start taking it as your doctor told you"),
    (re.compile(r"\bas\s+directed\b", re.I), "as your doctor told you"),
    (re.compile(r"\bif\s+required\b", re.I), "only if you need it"),
    (re.compile(r"\bif\s+necessary\b", re.I), "only if needed"),
    (re.compile(r"\bSOS\b", re.I), "only if needed"),
    (re.compile(r"\bPRN\b", re.I), "only if needed"),
    (re.compile(r"\bnil\s+by\s+mouth\b", re.I), "nothing to eat or drink"),
    (re.compile(r"\bnil\s+orally\b", re.I), "nothing by mouth"),
    (re.compile(r"\bNPO\b", re.I), "nothing by mouth"),
    (re.compile(r"\breview\s+in\s+OPD\b", re.I), "come to the clinic for a check-up"),
]

FREQ_PHRASES = {
    "OD": "once a day",
    "QD": "once a day",
    "BD": "twice a day",
    "BID": "twice a day",
    "TDS": "three times a day",
    "TID": "three times a day",
    "QID": "four times a day",
    "HS": "at night",
    "STAT": "right away, as directed",
    "SOS": "only if needed",
    "PRN": "only if needed",
}


def _gloss(text: str) -> str:
    out = text
    for term, plain in sorted(GLOSSARY.items(), key=lambda kv: -len(kv[0])):
        out = re.sub(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", plain, out, flags=re.I)
    for pattern, replacement in PLAIN_PHRASES:
        out = pattern.sub(replacement, out)
    return out


def simplify_medication(item: ExtractedItem, med: Medication) -> str:
    parts: list[str] = []
    name = med.name
    if med.strength:
        parts.append(f"{name} {med.strength}")
    else:
        parts.append(name)
    if med.dose:
        parts.append(f", take {med.dose}")
    else:
        parts.append(", take it as written on the pack")
    if med.with_food is True:
        parts.append(" after food")
    elif med.with_food is False:
        parts.append(" before food")
    code = (med.frequency_code or "").upper()
    if code in FREQ_PHRASES:
        parts.append(f", {FREQ_PHRASES[code]}")
    elif med.frequency_text:
        parts.append(f", {med.frequency_text} (as written)")
    if med.duration_text:
        parts.append(f", {med.duration_text}")
    ordered = sorted({(s.time_of_day, s.slot_label) for s in med.schedules})
    slots = [label for _, label in ordered]
    if slots:
        parts.append(f". Times: {', '.join(slots)}.")
    else:
        parts.append(".")
    return "".join(parts)


def simplify_text(raw: str) -> str:
    text = _gloss(raw).strip()
    text = re.sub(r"\s+", " ", text)
    if text and text[0].islower():
        text = text[0].upper() + text[1:]
    if text and text[-1] not in ".!?":
        text += "."
    return text


def run_simplification(db, document, items: list[ExtractedItem], llm=None) -> SimplificationOutput:
    output = SimplificationOutput()
    for item in items:
        if item.item_type == "medication" and item.medication is not None:
            simplified = simplify_medication(item, item.medication)
        else:
            simplified = simplify_text(item.raw_text)
        item.simplified_text = simplified
        output.items.append(SimplifiedItem(item_id=item.id, simplified_text=simplified))

    if llm is not None and getattr(llm, "provider", "mock") != "mock":
        try:
            _llm_simplify(llm, items)
        except Exception as exc:
            logger.warning("simplification.llm_failed %s", type(exc).__name__)

    db.flush()
    run = make_agent_run(
        document_id=document.id,
        agent="simplification",
        prompt_version=AGENT_PROMPT_VERSION,
        input_text="\n".join(i.raw_text for i in items),
        output=output.model_dump(),
        model_provider=getattr(llm, "provider", "deterministic"),
        model_id=getattr(llm, "model_id", "glossary+v1"),
        duration_ms=0,
    )
    db.add(run)
    db.flush()
    return output


def _llm_simplify(llm, items: list[ExtractedItem]) -> None:
    from app.agents.llm import extract_json_block

    system = load_prompt("simplification")
    payload = "\n".join(f"[item:{i.id}] {i.raw_text}" for i in items)
    result = llm.complete_json(system, f"<source>\n{payload}\n</source>")
    data = extract_json_block(result.text)
    by_id = {i.id: i for i in items}
    for entry in data.get("items", []):
        item = by_id.get(entry.get("item_id"))
        candidate = (entry.get("simplified_text") or "").strip()
        # Reject rewrites that drop or invent numbers — the gate would flag them,
        # but we keep the safe deterministic text instead.
        from app.agents.parsing import numbers_in

        if item and candidate and numbers_in(candidate) <= numbers_in(item.raw_text):
            item.simplified_text = candidate
