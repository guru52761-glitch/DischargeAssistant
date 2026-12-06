from __future__ import annotations

import re

from pydantic import ValidationError

from app.agents.base import LLMClient, load_prompt
from app.agents.contracts import PatientAssistanceOutput

_EMERGENCY_RE = re.compile(
    r"\b(chest pain|shortness of breath|trouble breathing|can't breathe|cannot breathe|"
    r"unconscious|fainting|severe bleeding|bleeding heavily|seizure|suicidal|emergency)\b",
    re.I,
)
_MEDICAL_ADVICE_RE = re.compile(
    r"\b(double my dose|increase dose|stop taking|skip my|diagnose|what disease do i have|prescribe)\b",
    re.I,
)


def run_patient_assistance_agent(
    question: str,
    verified_items: list[dict],
    llm: LLMClient | None = None,
) -> tuple[PatientAssistanceOutput, str]:
    """
    Run Agent 5 (Patient Assistance Agent) over verified items only.
    Enforces emergency escalation, no medical advice, and citation requirements.
    """
    prompt_text, prompt_version = load_prompt("patient_assistance", "v1")
    client = llm or LLMClient()

    if _EMERGENCY_RE.search(question):
        return (
            PatientAssistanceOutput(
                answer=(
                    "If you are experiencing emergency or warning symptoms, please contact your doctor "
                    "or call local emergency services right away. This assistant explains your discharge "
                    "document. It does not replace your doctor."
                ),
                cited_item_ids=[],
                refusal_reason="emergency_escalation",
            ),
            prompt_version,
        )

    if _MEDICAL_ADVICE_RE.search(question):
        return (
            PatientAssistanceOutput(
                answer=(
                    "I cannot diagnose conditions or recommend changing your medication dose. "
                    "Please ask your doctor. This assistant explains your discharge document. "
                    "It does not replace your doctor."
                ),
                cited_item_ids=[],
                refusal_reason="medical_advice",
            ),
            prompt_version,
        )

    if client.is_live and verified_items:
        prompt_text_v2, prompt_version_v2 = load_prompt("patient_assistance", "v2")
        raw = client.try_complete_json(
            prompt_text_v2,
            {"question": question, "verified_items": verified_items},
        )
        if raw is not None:
            try:
                out = PatientAssistanceOutput.model_validate(raw)
            except ValidationError:
                out = None
            if out is not None:
                valid_ids = {str(it["id"]) for it in verified_items}
                out.cited_item_ids = [cid for cid in out.cited_item_ids if cid in valid_ids]
                client.last_engine = "llm"
                if not out.refusal_reason and not out.cited_item_ids:
                    # Answers without citations are rejected (ARCHITECTURE §4.4)
                    return _not_in_document(), prompt_version_v2
                return out, prompt_version_v2

    # Deterministic keyword-grounded retrieval for mock/local mode (and LLM fallback)
    client.last_engine = "rules"
    q = question.lower()
    q_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", q) if w not in _STOPWORDS}
    wanted_types = {t for word, types in _TOPIC_WORDS.items() if word in q for t in types}
    matched: list[dict] = []
    for it in verified_items:
        haystack = f"{it.get('item_type', '')} {it.get('text', '')}".lower()
        if it.get("item_type") in wanted_types or any(tok in haystack for tok in q_tokens):
            matched.append(it)

    if not matched:
        return _not_in_document(), prompt_version

    # Prefer items of the requested topic first
    matched.sort(key=lambda m: 0 if m.get("item_type") in wanted_types else 1)
    top = matched[:5]
    lines = "\n".join(f"• {m['text']}" for m in top)
    return (
        PatientAssistanceOutput(
            answer=f"Here is what your discharge document says:\n{lines}",
            cited_item_ids=[str(m["id"]) for m in top],
            refusal_reason=None,
        ),
        prompt_version,
    )


def _not_in_document() -> PatientAssistanceOutput:
    return PatientAssistanceOutput(
        answer="I don't see that in your discharge document. Please ask your doctor.",
        cited_item_ids=[],
        refusal_reason="not_in_document",
    )


_STOPWORDS = {
    "what", "when", "how", "the", "for", "and", "take", "should", "can", "does", "did", "my", "are",
    "you", "your", "with", "this", "that", "have", "about", "tell", "please", "which", "there", "any",
    "will", "need", "from", "much", "many", "time", "times", "day", "days",
}
_TOPIC_WORDS: dict[str, set[str]] = {
    "medicine": {"medication"}, "medication": {"medication"}, "tablet": {"medication"},
    "pill": {"medication"}, "dose": {"medication"}, "drug": {"medication"}, "capsule": {"medication"},
    "appointment": {"follow_up"}, "follow": {"follow_up"}, "visit": {"follow_up"},
    "come back": {"follow_up"}, "review": {"follow_up"}, "checkup": {"follow_up"}, "check-up": {"follow_up"},
    "avoid": {"precaution"}, "precaution": {"precaution"}, "careful": {"precaution"}, "care": {"precaution"},
    "eat": {"diet"}, "food": {"diet"}, "diet": {"diet"}, "drink": {"diet"},
    "exercise": {"activity"}, "walk": {"activity"}, "activity": {"activity"}, "work": {"activity"},
    "lift": {"activity"}, "warning": {"warning_sign"}, "danger": {"warning_sign"}, "symptom": {"warning_sign"},
    "worry": {"warning_sign"}, "diagnos": {"diagnosis", "summary"}, "condition": {"diagnosis", "summary"},
    "why was i": {"diagnosis", "summary"}, "illness": {"diagnosis", "summary"}, "admitted": {"summary"},
}
