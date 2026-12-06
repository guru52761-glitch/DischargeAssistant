from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass
class WebCallResult:
    token: str
    room_name: str
    agent_name: str


class VoiceProviderError(RuntimeError):
    """HeyKoala call failed. `public_message` is safe to show to the user."""

    def __init__(self, public_message: str, status_code: int | None = None) -> None:
        super().__init__(public_message)
        self.public_message = public_message
        self.status_code = status_code


def voice_readiness() -> dict:
    """Whether voice can work with the current configuration (no secrets returned)."""
    settings = get_settings()
    problems: list[str] = []
    if not settings.heykoala_api_key:
        problems.append("HEYKOALA_API_KEY is not set on the backend.")
    if settings.public_base_url_is_local:
        problems.append(
            "PUBLIC_BASE_URL points to localhost. HeyKoala must reach this backend's webhook over the "
            "internet, so set PUBLIC_BASE_URL to a public HTTPS URL (for example an ngrok or cloudflared tunnel)."
        )
    elif not settings.public_base_url.lower().startswith("https://"):
        problems.append("PUBLIC_BASE_URL should be an https:// URL so HeyKoala can call the webhook securely.")
    return {
        "enabled": not problems,
        "api_key_configured": bool(settings.heykoala_api_key),
        "public_base_url_ok": not settings.public_base_url_is_local,
        "base_url": settings.heykoala_base_url,
        "problems": problems,
    }


def create_heykoala_web_call(
    *,
    participant_name: str,
    participant_identity: str,
    webhook_url: str,
    voice_call_id: str,
) -> WebCallResult:
    """
    Call HeyKoala POST /webCall server-side with X-API-Key.
    Follows API_INTEGRATION.md A2 and B3 (no PHI in metadata).
    """
    settings = get_settings()
    if not settings.heykoala_api_key:
        raise VoiceProviderError("Voice is not configured: HEYKOALA_API_KEY is missing on the server.")

    url = f"{settings.heykoala_base_url.rstrip('/')}/webCall"
    headers = {
        "accept": "*/*",
        "X-API-Key": settings.heykoala_api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "participant_name": participant_name,
        "participant_identity": participant_identity,
        "webhook_url": webhook_url,
        "metadata": {"voice_call_id": voice_call_id},
        "noise_cancellation": True,
        "noise_cancellation_provider": "krisp_viva",
        "noise_cancellation_level": 75,
    }

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise VoiceProviderError("The voice service did not respond in time. Please try again.") from exc
    except httpx.HTTPError as exc:
        logger.error("HeyKoala /webCall unreachable", extra={"extra_data": {"err": type(exc).__name__}})
        raise VoiceProviderError(
            "Could not reach the voice service. Check the server's internet connection and HEYKOALA_BASE_URL."
        ) from exc

    if resp.status_code < 200 or resp.status_code >= 300:
        # Log the status code only, never the body (API_INTEGRATION.md A2)
        logger.error("HeyKoala /webCall failed", extra={"extra_data": {"status_code": resp.status_code}})
        if resp.status_code in (401, 403):
            msg = f"HeyKoala rejected the API key (HTTP {resp.status_code}). Check HEYKOALA_API_KEY on the server."
        elif resp.status_code == 404:
            msg = "HeyKoala /webCall was not found (HTTP 404). Check HEYKOALA_BASE_URL (expected https://worker.heykoala.ai)."
        elif resp.status_code == 429:
            msg = "The voice service is busy (rate limited). Please try again in a minute."
        else:
            msg = f"The voice service returned an error (HTTP {resp.status_code}). Please try again later."
        raise VoiceProviderError(msg, resp.status_code)

    try:
        data = resp.json()
        return WebCallResult(
            token=data["token"],
            room_name=data["room_name"],
            agent_name=data.get("agent_name", ""),
        )
    except (ValueError, KeyError, TypeError) as exc:
        raise VoiceProviderError("The voice service returned an unexpected response.") from exc
