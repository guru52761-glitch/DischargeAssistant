"""Server-side HeyKoala Web Call client. The API key never leaves the backend."""

from __future__ import annotations

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger("voice.client")


class VoiceUnavailable(Exception):
    """Raised when the provider is not configured or the call fails."""


def start_web_call(
    *,
    participant_name: str,
    participant_identity: str,
    webhook_url: str,
    metadata: dict,
) -> dict:
    if not settings.heykoala_api_key:
        raise VoiceUnavailable("voice_not_configured")
    url = settings.heykoala_base_url.rstrip("/") + "/webCall"
    payload = {
        "participant_name": participant_name,
        "participant_identity": participant_identity,
        "webhook_url": webhook_url,
        "metadata": metadata,
        "noise_cancellation": True,
        "noise_cancellation_provider": "krisp_viva",
        "noise_cancellation_level": 75,
    }
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"X-API-Key": settings.heykoala_api_key, "accept": "*/*"},
            timeout=15,
        )
    except httpx.HTTPError as exc:
        logger.warning("voice.webcall_transport_error %s", type(exc).__name__)
        raise VoiceUnavailable("voice_unreachable") from exc
    if response.status_code // 100 != 2:
        logger.warning("voice.webcall_failed status=%s", response.status_code)
        raise VoiceUnavailable("voice_failed")
    data = response.json()
    if not data.get("token"):
        raise VoiceUnavailable("voice_bad_response")
    return data
