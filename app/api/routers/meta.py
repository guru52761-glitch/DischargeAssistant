"""Public meta endpoints: runtime capabilities, sample document, demo accounts (dev only)."""

from __future__ import annotations

from fastapi import APIRouter

from app.agents.base import provider_status
from app.core.config import get_settings
from app.services.sample import SAMPLE_DISCHARGE_TEXT
from app.voice.client import voice_readiness

router = APIRouter(prefix="/meta", tags=["meta"])

DISCLAIMER = "This assistant explains your discharge document. It does not replace your doctor."

CONSENT_TEXTS = {
    "voice_assistant": (
        "I agree to use the voice assistant. My speech is processed by HeyKoala and its configured speech "
        "providers. The assistant only explains my verified discharge document and does not replace my doctor."
    ),
    "transcript_storage": (
        "Save the text of my voice conversations to my account so I can read them later. "
        "I can withdraw this at any time."
    ),
}


@router.get("/config")
def meta_config() -> dict:
    settings = get_settings()
    llm = provider_status(settings)
    voice = voice_readiness()
    return {
        "app_env": settings.app_env,
        "demo_mode": settings.is_development and settings.seed_demo_data,
        "disclaimer": DISCLAIMER,
        "max_upload_mb": settings.max_upload_mb,
        "allowed_upload_types": [".pdf", ".jpg", ".jpeg", ".png", ".txt"],
        "ai": {"provider": llm["provider"], "model": llm["model"], "live": llm["live"], "problem": llm["problem"]},
        "voice": {"enabled": voice["enabled"], "problems": voice["problems"]},
        "email_auto_verify": settings.email_auto_verify,
        "platform_admin_signup_enabled": bool(settings.platform_admin_signup_code),
        "require_staff_mfa": settings.require_staff_mfa,
        "consent_texts": CONSENT_TEXTS,
    }


@router.get("/sample-discharge")
def sample_discharge() -> dict:
    return {"title": "Sample discharge summary (synthetic)", "text": SAMPLE_DISCHARGE_TEXT}


@router.get("/demo-accounts")
def demo_accounts() -> dict:
    settings = get_settings()
    if not (settings.is_development and settings.seed_demo_data):
        return {"accounts": []}
    from app.seed import DEMO_ACCOUNTS, demo_password, usable_demo_accounts

    usable = usable_demo_accounts()
    return {
        "password": demo_password(),
        "accounts": [{"role": a["role"], "email": a["email"], "name": a["name"]} for a in usable],
        "hint": (
            None
            if len(usable) == len(DEMO_ACCOUNTS)
            else "Some demo accounts have old credentials. Run: python -m app.cli reset-demo (in backend/)"
        ),
    }
