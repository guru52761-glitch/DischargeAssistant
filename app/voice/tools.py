from __future__ import annotations


def build_voice_tools(public_base_url: str, tool_token: str) -> list[dict]:
    """Build the four read-only GET tool definitions per API_INTEGRATION.md B6."""
    base = public_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {tool_token}"}
    return [
        {
            "name": "get_medication_schedule",
            "description": (
                "Get the patient's verified medicine schedule from their discharge document. "
                "Call this when the patient asks which medicines to take, when, or how."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/medications",
            "headers": headers,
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
                "Get the patient's verified follow-up appointments and tests. "
                "Call this when the patient asks when to come back or see the doctor."
            ),
            "method": "GET",
            "url": f"{base}/api/v1/voice/tools/follow-ups",
            "headers": headers,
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
            "headers": headers,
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
            "headers": headers,
        },
    ]
