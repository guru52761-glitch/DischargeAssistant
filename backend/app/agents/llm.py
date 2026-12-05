"""LLM client abstraction (NFR-6: provider is swappable).

`mock` is the default so the whole pipeline is runnable offline with
deterministic, traceable output (used by tests and the dev environment).
`openai-compatible` calls any /chat/completions endpoint configured via
LLM_BASE_URL / LLM_API_KEY / LLM_MODEL — the provider itself remains an open
decision (CLAUDE.md §7).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("llm")


@dataclass
class LLMResult:
    text: str
    provider: str
    model_id: str
    token_usage: dict | None = None


class LLMClient:
    def complete_json(self, system: str, user: str) -> LLMResult:  # pragma: no cover - interface
        raise NotImplementedError

    @property
    def provider(self) -> str:
        return settings.llm_provider

    @property
    def model_id(self) -> str:
        return settings.llm_model


class OpenRouterCompatClient(LLMClient):
    """Any OpenAI-compatible chat-completions API."""

    def complete_json(self, system: str, user: str) -> LLMResult:
        base = (settings.llm_base_url or "").rstrip("/")
        if not base:
            raise RuntimeError("LLM_BASE_URL is not configured")
        url = base + ("" if base.endswith("/chat/completions") else "/chat/completions")
        payload = {
            "model": settings.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }
        headers = {"Content-Type": "application/json"}
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"
        response = httpx.post(url, json=payload, headers=headers, timeout=settings.llm_timeout_seconds)
        response.raise_for_status()
        data = response.json()
        text = data["choices"][0]["message"]["content"]
        return LLMResult(
            text=text,
            provider="openai-compatible",
            model_id=settings.llm_model,
            token_usage=data.get("usage"),
        )


def extract_json_block(text: str) -> dict:
    """Agents must accept JSON possibly wrapped in markdown fences."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    return json.loads(text)


def get_llm_client() -> LLMClient:
    if settings.llm_provider in {"openai-compatible", "openai", "openrouter"}:
        return OpenRouterCompatClient()
    # Imported lazily to avoid a circular import with the mock's contracts use.
    from app.agents.mock_llm import MockLLMClient

    return MockLLMClient()
