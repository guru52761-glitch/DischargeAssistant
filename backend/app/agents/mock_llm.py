"""Offline mock LLM (default provider). The deterministic agents handle the
pipeline; this client simply refuses to be used as a generative model so no
network call can happen in dev/test by accident."""

from __future__ import annotations

from app.agents.llm import LLMClient, LLMResult


class MockLLMClient(LLMClient):
    @property
    def provider(self) -> str:
        return "mock"

    @property
    def model_id(self) -> str:
        return "deterministic"

    def complete_json(self, system: str, user: str) -> LLMResult:
        return LLMResult(text="{}", provider="mock", model_id="deterministic")
