"""LLM provider abstraction for the document pipeline (NFR-6: swappable provider).

Providers (LLM_PROVIDER):
- ``mock`` (default): no network calls. Agents use their deterministic, source-anchored
  rule engines. Always available, so the app works without any API key.
- ``openrouter``: OpenRouter's OpenAI-compatible API (https://openrouter.ai/api/v1).
- ``openai`` / ``openai-compatible``: any OpenAI-compatible ``/chat/completions`` endpoint
  (LLM_BASE_URL, default https://api.openai.com/v1).
- ``bedrock``: AWS Bedrock Runtime Converse API authenticated with a Bedrock API key
  (BEDROCK_API_KEY or AWS_BEARER_TOKEN_BEDROCK) in AWS_REGION.

If a live provider is misconfigured or a call fails, agents fall back to the rule engine
and the run is recorded with provider ``rules`` so the UI can say so honestly.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

PROMPTS_DIR = Path(__file__).parent / "prompts"
logger = get_logger(__name__)

OPENAI_COMPATIBLE = {"openai", "openai-compatible", "openrouter"}
LIVE_PROVIDERS = OPENAI_COMPATIBLE | {"bedrock"}
DEFAULT_MODELS = {
    "openrouter": "openai/gpt-4o-mini",
    "openai": "gpt-4o-mini",
    "openai-compatible": "gpt-4o-mini",
}


class LLMError(RuntimeError):
    """Raised when a live provider call fails. Message never contains PHI."""


def load_prompt(name: str, version: str = "v1") -> tuple[str, str]:
    """Load a versioned prompt file and return (prompt_text, prompt_version)."""
    filename = f"{name}.{version}.md"
    path = PROMPTS_DIR / filename
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {filename}")
    return path.read_text(encoding="utf-8"), f"{name}.{version}"


def sha256_json(data: Any) -> str:
    """Deterministic SHA-256 hash of JSON-serializable input."""
    encoded = json.dumps(data, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse a JSON object from model output that may be wrapped in markdown fences."""
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Model output is not a JSON object")
    return data


def provider_status(settings: Settings | None = None) -> dict[str, Any]:
    """Describe the configured provider without exposing secrets."""
    s = settings or get_settings()
    provider = s.llm_provider
    problem: str | None = None
    if provider == "mock":
        problem = None
    elif provider not in LIVE_PROVIDERS:
        problem = f"Unknown LLM_PROVIDER '{provider}'"
    elif provider == "bedrock":
        if not (s.bedrock_api_key or s.aws_bearer_token_bedrock):
            problem = "BEDROCK_API_KEY (or AWS_BEARER_TOKEN_BEDROCK) is not set"
        elif not s.llm_model:
            problem = "LLM_MODEL (Bedrock model or inference-profile ID) is not set"
    elif not s.llm_api_key:
        problem = "LLM_API_KEY is not set"
    live = provider in LIVE_PROVIDERS and problem is None
    return {
        "provider": provider,
        "model": (s.llm_model or DEFAULT_MODELS.get(provider, "")) if live else "rules",
        "live": live,
        "problem": problem,
    }


class LLMClient:
    """Provider-neutral JSON completion client used by the document agents."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.last_engine: str = "rules"
        self.errors: list[str] = []

    # -- identity -----------------------------------------------------------
    @property
    def provider(self) -> str:
        return self.settings.llm_provider

    @property
    def model_id(self) -> str:
        return self.settings.llm_model or DEFAULT_MODELS.get(self.provider, "rules")

    @property
    def is_live(self) -> bool:
        return bool(provider_status(self.settings)["live"])

    def engine_label(self) -> tuple[str, str]:
        """(model_provider, model_id) of the engine used by the last agent call."""
        if self.last_engine == "llm":
            return self.provider, self.model_id
        return "rules", "deterministic-v1"

    # -- calls --------------------------------------------------------------
    def try_complete_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any] | None:
        """Return parsed JSON from the live provider, or None (mock mode or failure)."""
        if not self.is_live:
            return None
        try:
            return self.complete_json(system_prompt, user_payload)
        except Exception as exc:  # network, HTTP, parsing — fall back to rules
            self.errors.append(type(exc).__name__)
            # Only provider/transport errors carry safe messages; parsing errors may echo PHI.
            detail = str(exc)[:200] if isinstance(exc, (LLMError, httpx.HTTPError)) else ""
            logger.error(
                "LLM call failed; falling back to rule engine",
                extra={"extra_data": {"provider": self.provider, "err": type(exc).__name__, "detail": detail}},
            )
            return None

    def complete_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any]:
        if not self.is_live:
            raise LLMError(provider_status(self.settings)["problem"] or "LLM provider is in mock mode")
        user_text = json.dumps(user_payload, ensure_ascii=False)
        if self.provider == "bedrock":
            text = self._bedrock_converse(system_prompt, user_text)
        else:
            text = self._openai_chat(system_prompt, user_text)
        return parse_json_object(text)

    def _openai_chat(self, system_prompt: str, user_text: str) -> str:
        s = self.settings
        if self.provider == "openrouter":
            base_url = (s.llm_base_url or "https://openrouter.ai/api/v1").rstrip("/")
        else:
            base_url = (s.llm_base_url or "https://api.openai.com/v1").rstrip("/")
        url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {s.llm_api_key}", "Content-Type": "application/json"}
        if self.provider == "openrouter":
            headers["X-Title"] = "Discharge Assistant AI"
        body = {
            "model": self.model_id,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text},
            ],
        }
        with httpx.Client(timeout=s.llm_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise LLMError(f"{self.provider} returned HTTP {resp.status_code}")
        data = resp.json()
        try:
            return data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError("Unexpected chat-completions response shape") from exc

    def _bedrock_converse(self, system_prompt: str, user_text: str) -> str:
        s = self.settings
        token = s.bedrock_api_key or s.aws_bearer_token_bedrock
        url = (
            f"https://bedrock-runtime.{s.aws_region}.amazonaws.com/model/"
            f"{quote(self.model_id, safe='')}/converse"
        )
        body = {
            "system": [{"text": system_prompt + "\nRespond with a single JSON object only."}],
            "messages": [{"role": "user", "content": [{"text": user_text}]}],
            "inferenceConfig": {"temperature": 0.1, "maxTokens": 4096},
        }
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        with httpx.Client(timeout=s.llm_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=body)
        if resp.status_code >= 400:
            raise LLMError(f"bedrock returned HTTP {resp.status_code}")
        data = resp.json()
        try:
            blocks = data["output"]["message"]["content"]
            return "".join(b.get("text", "") for b in blocks)
        except (KeyError, TypeError) as exc:
            raise LLMError("Unexpected Bedrock Converse response shape") from exc
