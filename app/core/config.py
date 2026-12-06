from __future__ import annotations

import base64
import json
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ directory (this file lives in backend/app/core/config.py)
BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent

_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "[::1]")


def _dev_secrets_file() -> Path:
    return BACKEND_DIR / "var" / ".dev_secrets.json"


def _load_or_create_dev_secrets() -> dict[str, str]:
    """Persist generated secrets for local development so restarts keep sessions and
    encrypted data readable. The file lives in backend/var/ (gitignored)."""
    path = _dev_secrets_file()
    data: dict[str, str] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    changed = False
    if not data.get("jwt_secret"):
        data["jwt_secret"] = secrets.token_urlsafe(48)
        changed = True
    if not data.get("data_encryption_key"):
        data["data_encryption_key"] = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
        changed = True
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    return data


class Settings(BaseSettings):
    """Application settings loaded from environment variables (see SETUP.md)."""

    model_config = SettingsConfigDict(
        env_file=(str(REPO_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Core
    app_env: str = "development"
    public_base_url: str = "http://localhost:8000"
    frontend_origin: str = "http://localhost:5173"
    # Extra comma-separated CORS origins (optional)
    cors_origins: str = ""
    database_url: str = "sqlite+pysqlite:///./var/discharge_assistant.db"
    jwt_secret: str = ""
    data_encryption_key: str = ""
    document_storage_dir: Path = Path("./var/documents")
    max_upload_mb: int = 20
    max_pages: int = 30

    # Auth & cookies
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    cookie_secure: bool = False
    # When true, doctor / hospital_admin / platform_admin need MFA for privileged
    # actions (SECURITY.md §2). Login itself is never blocked by a missing MFA setup.
    require_staff_mfa: bool = False
    # Optional code that allows self-registration of a platform_admin account.
    # Leave empty to disable (use `python -m app.cli create-admin` instead).
    platform_admin_signup_code: str = ""
    # Create demo accounts + a synthetic sample document on startup (development only)
    seed_demo_data: bool = True
    login_max_failures: int = 5
    login_lockout_minutes: int = 15

    # OCR / documents
    ocr_engine: str = "tesseract"
    tesseract_cmd: str = ""
    ocr_langs: str = "eng"
    ocr_min_confidence: float = 0.80

    # Document-pipeline LLM: mock | openrouter | openai | openai-compatible | bedrock
    llm_provider: str = "mock"
    llm_model: str = ""
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_timeout_seconds: int = 60
    # AWS Bedrock (Converse API with a Bedrock API key / bearer token)
    aws_region: str = "us-east-1"
    bedrock_api_key: str = ""
    aws_bearer_token_bedrock: str = ""

    # HeyKoala voice
    heykoala_api_key: str = ""
    heykoala_base_url: str = "https://worker.heykoala.ai"
    voice_stt_provider: str = "sarvam"
    voice_stt_language: str = "en-IN"
    voice_llm_model: str = "openai/gpt-5.4-mini"
    voice_llm_temperature: float = 0.4
    voice_tts_provider: str = "sarvam"
    voice_max_call_seconds: int = 480
    voice_max_silence_seconds: int = 60

    # Web Push & Email
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@example.com"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "noreply@example.com"

    @model_validator(mode="after")
    def _finalize(self) -> "Settings":
        # Resolve relative SQLite and storage paths against backend/ so the app works
        # no matter which directory uvicorn is started from.
        if self.database_url.startswith("sqlite") and ":memory:" not in self.database_url:
            prefix, _, raw_path = self.database_url.partition("///")
            if raw_path and not Path(raw_path).is_absolute():
                resolved = (BACKEND_DIR / raw_path).resolve()
                self.database_url = f"{prefix}///{resolved.as_posix()}"
        if not self.document_storage_dir.is_absolute():
            self.document_storage_dir = (BACKEND_DIR / self.document_storage_dir).resolve()

        if not self.jwt_secret or not self.data_encryption_key:
            if self.is_production:
                raise ValueError(
                    "JWT_SECRET and DATA_ENCRYPTION_KEY must be set in production. See SETUP.md."
                )
            dev = _load_or_create_dev_secrets()
            self.jwt_secret = self.jwt_secret or dev["jwt_secret"]
            self.data_encryption_key = self.data_encryption_key or dev["data_encryption_key"]

        self.llm_provider = (self.llm_provider or "mock").strip().lower()
        self.heykoala_base_url = self.heykoala_base_url.strip().rstrip("/")
        if self.heykoala_base_url.lower().endswith("/webcall"):
            self.heykoala_base_url = self.heykoala_base_url[: -len("/webCall")]
        self.heykoala_api_key = self.heykoala_api_key.strip()
        self.llm_api_key = self.llm_api_key.strip()
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    @property
    def is_development(self) -> bool:
        return self.app_env.lower() in {"development", "dev", "local"}

    @property
    def allowed_origins(self) -> list[str]:
        origins = {self.frontend_origin.rstrip("/")}
        origins.update(o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip())
        if not self.is_production:
            # Local dev: accept both localhost and 127.0.0.1 variants of the Vite server.
            origins.update(
                {
                    "http://localhost:5173",
                    "http://127.0.0.1:5173",
                    "http://localhost:4173",
                    "http://127.0.0.1:4173",
                }
            )
        return sorted(origins)

    @property
    def public_base_url_is_local(self) -> bool:
        url = self.public_base_url.lower()
        return any(f"//{h}" in url for h in _LOCAL_HOSTS)

    @property
    def email_auto_verify(self) -> bool:
        """Without an SMTP server in development, emails are marked verified on signup."""
        return not self.smtp_host and not self.is_production


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
