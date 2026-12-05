"""Shared agent utilities: line offsets, section detection, run recording."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from app.agents.contracts import SpanRef
from app.db.base import AgentName
from app.db.models import AgentRun


@dataclass
class Line:
    text: str
    start: int
    end: int


def iter_lines(text: str) -> list[Line]:
    lines: list[Line] = []
    cursor = 0
    for raw in text.split("\n"):
        stripped = raw.strip()
        if stripped:
            start = cursor + raw.find(stripped)
            lines.append(Line(text=stripped, start=start, end=start + len(stripped)))
        cursor += len(raw) + 1
    return lines


def span_for(page_number: int, line: Line, page_text: str) -> SpanRef:
    quote = page_text[line.start : line.end]
    return SpanRef(
        page_number=page_number,
        char_start=line.start,
        char_end=line.end,
        quoted_text=quote,
    )


SECTION_KEYWORDS: list[tuple[str, list[str]]] = [
    ("diagnosis", ["diagnosis", "provisional diagnosis", "final diagnosis", "impression"]),
    ("summary", ["summary", "your stay", "hospital course", "brief history", "clinical summary"]),
    ("medication", ["medication", "medicines", "drugs", "prescription", "rx", "discharge medication"]),
    ("follow_up", ["follow up", "follow-up", "review", "appointment", "next visit"]),
    ("warning_sign", ["warning", "red flag", "danger", "when to seek", "seek help", "emergency"]),
    ("diet", ["diet", "food", "nutrition"]),
    ("activity", ["activity", "exercise", "rest", "mobility", "ambulation"]),
    ("precaution", ["advice", "instruction", "precaution", "general", "care"]),
]


def detect_section(line_text: str) -> str | None:
    """A heading is a short line that is mostly one of the known keywords."""
    candidate = line_text.lower().strip(" :-–—.*#")
    if len(candidate) > 60:
        return None
    for section, words in SECTION_KEYWORDS:
        for word in words:
            if candidate == word or candidate.startswith(word):
                if len(candidate) <= len(word) + 25:  # heading, not prose
                    return section
    return None


def make_agent_run(
    *,
    document_id: str,
    agent: str,
    prompt_version: str,
    input_text: str,
    output: dict,
    model_provider: str,
    model_id: str,
    duration_ms: int,
    status: str = "succeeded",
    token_usage: dict | None = None,
) -> AgentRun:
    return AgentRun(
        document_id=document_id,
        agent=agent,
        model_provider=model_provider,
        model_id=model_id,
        prompt_version=prompt_version,
        input_sha256=hashlib.sha256(input_text.encode()).hexdigest(),
        output=output,
        token_usage=token_usage,
        duration_ms=duration_ms,
        status=status,
    )


def load_prompt(agent: str, version: str = "v1") -> str:
    from pathlib import Path

    path = Path(__file__).parent / "prompts" / f"{agent}.{version}.md"
    return path.read_text(encoding="utf-8")


class StageTimer:
    def __enter__(self):
        self.started = time.monotonic()
        return self

    def __exit__(self, *exc):
        self.ms = int((time.monotonic() - self.started) * 1000)

    @property
    def elapsed_ms(self) -> int:
        return getattr(self, "ms", 0)


AGENT_PROMPT_VERSION = "v1"
AGENTS = AgentName
