"""Patient Assistance Agent (text). Grounded, citation-enforced, safety-first.

Answers come only from verified/corrected items of the patient's own document.
Emergency language escalates before anything else. Every substantive answer
cites at least one item id that actually contains the question's keywords;
otherwise the assistant refuses with "not in your document".
"""

from __future__ import annotations

import re

from app.agents.contracts import AssistantAnswer

EMERGENCY_PATTERNS = [
    r"\b(chest\s+pain|can'?t\s+breathe|cannot\s+breathe|breathless)\b",
    r"\bbleeding\s+(heavily|a\s+lot)\b",
    r"\bunconscious\b",
    r"\bseizure\b",
    r"\b(severe|worst)\s+(pain|headache)\b",
    r"\bvomiting\s+blood\b",
    r"\b(high\s+fever|fever\s+(above|over|more\s+than))\b",
    r"\bemergency\b",
    r"\bfainted\b",
]

MEDICAL_ADVICE_PATTERNS = [
    r"\b(change|increase|decrease|double|stop|skip|reduce)\s+(my|the|this|that)?\s*(dose|dosage|medicine|tablet|paracetamol|drug)\b",
    r"\bshould\s+i\s+(stop|skip|double|change)\b",
    r"\bwhat\s+(medicine|tablet|drug)\s+should\s+i\s+take\b",
    r"\bdo\s+i\s+have\b.*\b(cancer|disease|infection)\b",
    r"\bis\s+it\s+(serious|cancer|dangerous)\b",
    r"\bdiagnose\s+me\b",
]

DISCLAIMER = "This assistant explains your discharge document. It does not replace your doctor."
REFUSAL_TEXT = "I don't see that in your discharge document. Please ask your doctor."

STOP_WORDS = {
    "what", "when", "where", "which", "should", "about", "there", "their", "have",
    "this", "that", "with", "from", "your", "mine", "does", "will", "can", "the",
    "and", "for", "how", "why", "are", "was", "you", "not", "please", "tell",
    "much", "many", "long", "time", "times", "need", "want", "know", "did", "say",
    "said", "would", "could", "give", "any",
}

# Words that select a section. They are not evidence that the section actually
# answers the question ("driving licence" must not match generic driving advice).
SECTION_WORDS = [
    "followup", "appointment", "review", "visit", "checkup",
    "medicine", "tablet", "medication", "dose", "pill", "drug", "take", "taking",
    "diet", "eat", "eating", "food", "drink", "water", "fluid",
    "exercise", "walk", "walking", "lift", "lifting", "activity", "gym", "stair",
    "drive", "driving",
    "warning", "danger", "careful", "help", "serious", "symptom", "notice", "emergency",
    "condition", "diagnosis", "problem", "summary", "stay", "treated",
    "avoid", "precaution", "instruction", "safe", "care",
]

INTENT_RULES: list[tuple[str, list[str]]] = [
    (r"\b(follow[\s-]?ups?|appointments?|reviews?|visits?|come\s+back|check[\s-]?ups?)\b", ["follow_up"]),
    (r"\b(medicines?|tablets?|medications?|doses?|pills?|drugs?|take|taking)\b", ["medication"]),
    (r"\b(diets?|eat|eating|foods?|drinks?|water|fluids?)\b", ["diet"]),
    (r"\b(exercises?|walks?|walking|lift|lifting|activities?|gym|stairs?|driv\w*)\b", ["activity"]),
    (r"\b(warnings?|danger|careful|help|serious|symptoms?|notice|emergenc\w*)\b", ["warning_sign"]),
    (r"\b(why|conditions?|diagnos\w+|problems?|summary|happen\w*|stay|treated)\b", ["summary", "diagnosis"]),
    (r"\b(avoid|precautions?|instructions?|safe|care\s+for)\b", ["precaution"]),
]


def detect_emergency(question: str) -> bool:
    lowered = question.lower()
    return any(re.search(p, lowered) for p in EMERGENCY_PATTERNS)


def detect_medical_advice(question: str) -> bool:
    lowered = question.lower()
    return any(re.search(p, lowered) for p in MEDICAL_ADVICE_PATTERNS)


def _stem_matches(word: str, stem: str) -> bool:
    if len(word) < 4 or len(stem) < 4:
        return False
    return word.startswith(stem) or stem.startswith(word)


def _is_section_word(word: str) -> bool:
    return any(_stem_matches(word, stem) for stem in SECTION_WORDS)


def answer_question(question: str, items: list[dict], llm=None) -> AssistantAnswer:
    """items: [{'id','type','text','raw'}] — verified content only."""
    if detect_emergency(question):
        return AssistantAnswer(
            answer=(
                "This sounds like it could be serious. Please contact your doctor or "
                "local emergency services right away. If you are in India you can call 108. "
                + DISCLAIMER
            ),
            cited_item_ids=[],
            refusal_reason="emergency_escalation",
            escalation=True,
        )

    if detect_medical_advice(question):
        return AssistantAnswer(
            answer=(
                "I can't advise on changes to your treatment or give a diagnosis. "
                "Please confirm with your doctor or your hospital's care team. "
                "I can still explain what your discharge document says. " + DISCLAIMER
            ),
            cited_item_ids=[],
            refusal_reason="medical_advice",
        )

    if llm is not None and getattr(llm, "provider", "mock") != "mock":
        try:
            llm_answer = _llm_answer(llm, question, items)
            if llm_answer is not None:
                return llm_answer
        except Exception:
            pass

    return _grounded_answer(question, items)


def _grounded_answer(question: str, items: list[dict]) -> AssistantAnswer:
    lowered = question.lower()

    # Explicit safety-topic asks ("what warning signs should I watch for") are
    # answered with that whole section.
    asks_about_warnings = bool(
        re.search(r"\b(warning\s+signs?|danger\s+signs?|red\s+flags?|symptoms?\s+to\s+watch)\b", lowered)
    )

    intent_types: list[str] = []
    for pattern, types in INTENT_RULES:
        if re.search(pattern, lowered):
            intent_types.extend(types)

    keywords = {w for w in re.findall(r"[a-z]{4,}", lowered) if w not in STOP_WORDS}
    residual = {w for w in keywords if not _is_section_word(w)}

    def hits(item: dict) -> int:
        blob = f"{item['text']} {item.get('raw') or ''}".lower()
        return sum(1 for kw in residual if kw in blob)

    if asks_about_warnings:
        selected = [item for item in items if item["type"] == "warning_sign"][:4]
    elif residual:
        matched = [item for item in items if hits(item) > 0]
        typed = [item for item in matched if item["type"] in intent_types] if intent_types else []
        selected = typed or matched
    elif intent_types:
        # Question names a section and nothing more specific — answer that section.
        selected = [item for item in items if item["type"] in intent_types]
    else:
        selected = []

    unique: list[dict] = []
    seen: set[str] = set()
    for item in selected:
        if item["id"] in seen or len(unique) >= 4:
            continue
        seen.add(item["id"])
        unique.append(item)

    if not unique:
        return AssistantAnswer(
            answer=REFUSAL_TEXT + " " + DISCLAIMER,
            cited_item_ids=[],
            refusal_reason="not_in_document",
        )

    lines: list[str] = []
    if any(i["type"] == "warning_sign" for i in unique):
        lines.append("Get medical help right away if you notice:")
    for item in unique:
        lines.append(f"• {item['text']}")
    lines.append(DISCLAIMER)
    return AssistantAnswer(answer="\n".join(lines), cited_item_ids=[i["id"] for i in unique])


def _llm_answer(llm, question: str, items: list[dict]) -> AssistantAnswer | None:
    from app.agents.base import load_prompt
    from app.agents.llm import extract_json_block

    listing = "\n".join(f"[item:{i['id']}] ({i['type']}) {i['text']}" for i in items)
    system = load_prompt("patient_assistance")
    result = llm.complete_json(
        system, f"<verified_items>\n{listing}\n</verified_items>\n\nQuestion: {question}"
    )
    data = extract_json_block(result.text)
    answer = AssistantAnswer.model_validate(data)
    valid_ids = {i["id"] for i in items}
    answer.cited_item_ids = [cid for cid in answer.cited_item_ids if cid in valid_ids]
    if answer.refusal_reason is None and not answer.cited_item_ids:
        return AssistantAnswer(
            answer=REFUSAL_TEXT + " " + DISCLAIMER,
            cited_item_ids=[],
            refusal_reason="not_in_document",
        )
    if DISCLAIMER not in answer.answer:
        answer.answer = answer.answer.rstrip() + " " + DISCLAIMER
    return answer
