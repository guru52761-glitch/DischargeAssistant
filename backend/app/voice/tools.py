"""Read-only voice tool definitions served to the HeyKoala agent
(API_INTEGRATION.md B6). No patient/document ids are accepted — scope comes
only from the per-call tool token."""

from __future__ import annotations

from app.core.config import settings

TOOL_TOKEN_HEADER = "Authorization"


def build_tools(tool_token: str) -> list[dict]:
    base = settings.public_base_url.rstrip("/")
    auth = {"Authorization": f"Bearer {tool_token}"}
    return [
        {
            "name": "get_medication_schedule",
            "description": (
                "Get the patient's verified medicine schedule from their discharge document. "
                "Call this when the patient asks which medicines to take, when, or how."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/medications",
            "headers": auth,
            "parameters": [
                {
                    "name": "time_slot",
                    "type": "string",
                    "description": "Optional part of day the patient asks about",
                    "enum": ["morning", "afternoon", "evening", "night"],
                    "location": "query",
                }
            ],
        },
        {
            "name": "get_follow_ups",
            "description": (
                "Get the patient's verified follow-up appointments and tests. Call this when "
                "the patient asks when to come back or see the doctor."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/follow-ups",
            "headers": auth,
        },
        {
            "name": "get_precautions_and_warning_signs",
            "description": (
                "Get verified precautions, diet and activity instructions, and warning signs "
                "that need medical attention. Call this when the patient asks what to avoid, "
                "what to eat, or what symptoms are dangerous."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/instructions",
            "headers": auth,
            "parameters": [
                {
                    "name": "category",
                    "type": "string",
                    "description": "Which kind of instruction",
                    "enum": ["precaution", "warning_sign", "diet", "activity"],
                    "location": "query",
                }
            ],
        },
        {
            "name": "get_discharge_summary",
            "description": (
                "Get the plain-language explanation of why the patient was in hospital. "
                "Call this when the patient asks about their condition or stay."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/summary",
            "headers": auth,
        },
    ]
