"""Builds the agent-config webhook response (< 10 s, precomputed data only)."""

from __future__ import annotations

from app.core.config import settings
from app.voice.prompts.voice_config import FIRST_MESSAGE, VOICE_SYSTEM_PROMPT
from app.voice.tools import build_tools

DEFAULT_VAD = {
    "min_silence_duration": 0.55,
    "activation_threshold": 0.5,
    "min_speech_duration": 0.05,
    "prefix_padding_duration": 0.5,
    "min_endpointing_delay": 0.3,
    "max_endpointing_delay": 1.5,
    "min_interruption_duration": 0.5,
    "min_interruption_words": 0,
    "resume_false_interruption": True,
    "false_interruption_timeout": 0.9,
}


def _stt_config() -> dict:
    if settings.voice_stt_provider == "inference":
        return {
            "provider": "inference",
            "config": {"model": "deepgram/nova-3", "language": settings.voice_stt_language or "en"},
        }
    return {
        "provider": "sarvam",
        "config": {"model": settings.voice_stt_model, "language": settings.voice_stt_language},
    }


def _tts_config() -> dict:
    if settings.voice_tts_provider == "inference":
        return {
            "provider": "inference",
            "config": {
                "model": "cartesia/sonic-3",
                "voice": settings.voice_tts_voice_id,
                "language": "en",
            },
        }
    return {
        "provider": "sarvam",
        "config": {
            "model": settings.voice_tts_model,
            "target_language_code": settings.voice_tts_language_code,
            "speaker": settings.voice_tts_speaker,
        },
    }


def _llm_config() -> dict:
    return {
        "provider": "inference",
        "config": {"model": settings.voice_llm_model, "temperature": settings.voice_llm_temperature},
    }


def build_agent_config(*, voice_call_id: str, tool_token: str, webhook_secret: str) -> dict:
    base = settings.public_base_url.rstrip("/")
    return {
        "system_prompt": VOICE_SYSTEM_PROMPT,
        "model_type": "standard",
        "first_message": FIRST_MESSAGE,
        "uninterruptible_greeting": True,
        "stt_config": _stt_config(),
        "llm_config": _llm_config(),
        "tts_config": _tts_config(),
        "vad_config": DEFAULT_VAD,
        "tools": build_tools(tool_token),
        "max_call_duration": settings.voice_max_call_seconds,
        "max_silence_seconds": settings.voice_max_silence_seconds,
        "inactivity_timeout": 20,
        "inactivity_message": "Are you still there?",
        "thinking_sound": True,
        "background_sound": False,
        "call_event_webhook": {
            "webhook_url": f"{base}/api/v1/voice/events/{voice_call_id}?k={webhook_secret}",
            "call_events": ["room_started", "room_finished", "participant_joined", "participant_left"],
        },
    }


def provider_summary() -> dict:
    """Sent to the browser for display only (no secrets)."""
    return {
        "stt": {"provider": settings.voice_stt_provider, "language": settings.voice_stt_language},
        "llm": {"model": settings.voice_llm_model},
        "tts": {"provider": settings.voice_tts_provider},
        "max_call_seconds": settings.voice_max_call_seconds,
    }
