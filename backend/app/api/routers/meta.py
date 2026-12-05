"""Public meta endpoints: demo accounts (dev only), consent texts, config flags."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings
from app.db.models import DischargeDocument
from app.db.session import SessionLocal
from app.schemas import DemoAccount, DemoAccountsOut

router = APIRouter(tags=["meta"])

CONSENT_TEXTS = {
    "terms": "I agree to the Terms of Use. This is a demonstration platform; outputs are not medical advice.",
    "data_processing": (
        "I agree that my uploaded discharge document is processed to create a recovery plan. "
        "Documents are stored encrypted. Text is sent only to the configured OCR and AI providers."
    ),
    "voice_assistant": (
        "I agree to use the voice assistant. My speech is handled by HeyKoala and its configured "
        "speech providers. The assistant explains only my discharge document and does not replace my doctor."
    ),
    "transcript_storage": (
        "I agree that the text of my voice conversations is stored so I can review it later. "
        "I can withdraw this consent at any time."
    ),
    "push_notifications": "I agree to receive reminder notifications. Notifications never contain medical details.",
}


@router.get("/meta/config")
def meta_config():
    return {
        "app_name": settings.app_name,
        "env": settings.app_env,
        "voice_enabled": settings.voice_enabled and bool(settings.heykoala_api_key),
        "ocr_engine": settings.ocr_engine,
        "llm_provider": settings.llm_provider,
        "demo_mode": settings.app_env == "development",
        "disclaimer": "This assistant explains your discharge document. It does not replace your doctor.",
        "max_upload_mb": settings.max_upload_mb,
        "consent_texts": CONSENT_TEXTS,
    }


@router.get("/meta/demo-accounts", response_model=DemoAccountsOut)
def demo_accounts():
    if settings.app_env != "development" or not settings.seed_demo_data:
        return DemoAccountsOut(accounts=[])
    from app.seed import DEMO_PASSWORD

    sample_status = None
    db = SessionLocal()
    try:
        doc = db.query(DischargeDocument).order_by(DischargeDocument.created_at.desc()).first()
        sample_status = doc.status if doc else None
    finally:
        db.close()
    return DemoAccountsOut(
        accounts=[
            DemoAccount(role="patient", email="patient@demo.dischargeassistant.app", name="Ananya (patient)", password=DEMO_PASSWORD),
            DemoAccount(role="doctor", email="doctor@demo.dischargeassistant.app", name="Dr. Arjun Rao", password=DEMO_PASSWORD),
            DemoAccount(role="hospital_admin", email="hospital@demo.dischargeassistant.app", name="Meera Nair (hospital admin)", password=DEMO_PASSWORD),
            DemoAccount(role="platform_admin", email="platform@demo.dischargeassistant.app", name="Platform admin", password=DEMO_PASSWORD),
        ],
        sample_document_status=sample_status,
    )


@router.get("/meta/consent-texts")
def consent_texts():
    return CONSENT_TEXTS
