from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.voice.tools import build_voice_tools

_VOICE_PROMPT_PATH = Path(__file__).parent / "prompts" / "voice.v1.md"


def build_agent_config(
    *,
    voice_call_id: str,
    webhook_secret: str,
    tool_token: str,
    preferred_language: str = "en-IN",
) -> dict:
    """
    Build the HeyKoala agent-config webhook response from precomputed settings/data.
    Executes in milliseconds (well under the 10-second HeyKoala limit).
    """
    settings = get_settings()
    base = settings.public_base_url.rstrip("/")
    system_prompt = _VOICE_PROMPT_PATH.read_text(encoding="utf-8")

    if settings.voice_stt_provider == "sarvam":
        stt_lang = preferred_language if preferred_language in {"en-IN", "unknown"} else settings.voice_stt_language
        stt_config = {"provider": "sarvam", "config": {"model": "saaras:v3", "language": stt_lang}}
    else:
        stt_config = {"provider": "inference", "config": {"model": "deepgram/nova-3", "language": "en"}}

    if settings.voice_tts_provider == "sarvam":
        tts_config = {
            "provider": "sarvam",
            "config": {"model": "bulbul:v3", "target_language_code": "en-IN", "speaker": "shubh"},
        }
    else:
        tts_config = {
            "provider": "inference",
            "config": {
                "model": "cartesia/sonic-3",
                "voice": "95d51f79-c397-46f9-b49a-23763d3eaa2d",
                "language": "en",
            },
        }

    return {
        "system_prompt": system_prompt,
        "model_type": "standard",
        "first_message": (
            "Hello, I'm your discharge assistant. I can explain your discharge instructions. "
            "I don't replace your doctor. What would you like to know?"
        ),
        "uninterruptible_greeting": True,
        "stt_config": stt_config,
        "llm_config": {
            "provider": "inference",
            "config": {
                "model": settings.voice_llm_model,
                "temperature": settings.voice_llm_temperature,
            },
        },
        "tts_config": tts_config,
        "vad_config": {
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
        },
        "tools": build_voice_tools(base, tool_token),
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
