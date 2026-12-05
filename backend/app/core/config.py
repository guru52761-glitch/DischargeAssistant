"""Application settings loaded from environment (.env supported)."""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env"), extra="ignore", case_sensitive=False)

    # Core
    app_env: str = "development"  # development | test | production
    app_name: str = "Discharge Assistant AI"
    public_base_url: str = "http://localhost:8000"
    frontend_origin: str = "http://localhost:5180"
    database_url: str = "sqlite:///./var/discharge.db"
    jwt_secret: str = "dev-only-insecure-secret-change-me-please-32bytes"
    data_encryption_key: str = ""
    document_storage_dir: str = "./var/documents"
    max_upload_mb: int = 20
    max_pages: int = 30
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    seed_demo_data: bool = True

    # OCR
    ocr_engine: str = "tesseract"  # tesseract | paddleocr | none
    tesseract_cmd: str = ""
    ocr_langs: str = "eng"
    ocr_min_confidence: float = 0.80

    # Document pipeline LLM
    llm_provider: str = "mock"  # mock | openai-compatible
    llm_model: str = "mock"
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: int = 60

    # HeyKoala voice
    heykoala_api_key: str = ""
    heykoala_base_url: str = "https://worker.heykoala.ai"
    voice_enabled: bool = False
    voice_stt_provider: str = "sarvam"
    voice_stt_language: str = "en-IN"
    voice_llm_model: str = "openai/gpt-5.4-mini"
    voice_llm_temperature: float = 0.4
    voice_tts_provider: str = "sarvam"
    voice_max_call_seconds: int = 480
    voice_max_silence_seconds: int = 60
    voice_tts_speaker: str = "shubh"
    voice_tts_language_code: str = "en-IN"
    voice_stt_model: str = "saaras:v3"
    voice_tts_model: str = "bulbul:v3"
    voice_tts_voice_id: str = "95d51f79-c397-46f9-b49a-23763d3eaa2d"

    # Web push / email
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@example.com"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "no-reply@example.com"

    @property
    def is_dev_like(self) -> bool:
        return self.app_env in {"development", "test"}

    @property
    def mysql_like(self) -> bool:  # pragma: no cover - defensive guard
        return self.database_url.startswith("mysql")

    def encryption_key_bytes(self) -> bytes:
        """32-byte AES key. In dev, derive stably from the JWT secret if unset."""
        if self.data_encryption_key:
            raw = base64.b64decode(self.data_encryption_key)
            if len(raw) != 32:
                raise ValueError("DATA_ENCRYPTION_KEY must decode to exactly 32 bytes")
            return raw
        if not self.is_dev_like:
            raise ValueError("DATA_ENCRYPTION_KEY is required outside development")
        return hashlib.sha256(b"dev-data-key:" + self.jwt_secret.encode()).digest()

    @property
    def storage_path(self) -> Path:
        p = Path(self.document_storage_dir)
        if not p.is_absolute():
            p = ROOT / p
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
