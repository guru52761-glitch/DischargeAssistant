from __future__ import annotations

import json
import logging
import re
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

request_id_ctx: ContextVar[str] = ContextVar("request_id", default="-")

# Patterns that must never appear in logs (tokens, secrets, raw PHI markers)
_SENSITIVE_KEY_RE = re.compile(
    r"(password|secret|token|api_key|x-api-key|authorization|phi|raw_text|"
    r"simplified_text|corrected_text|transcript|full_name|phone|dob|date_of_birth|text)",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)


def scrub_value(value: Any) -> Any:
    """Redact sensitive strings and nested dictionary values before logging."""
    if isinstance(value, dict):
        return {
            k: "[REDACTED]" if _SENSITIVE_KEY_RE.search(str(k)) else scrub_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [scrub_value(item) for item in value]
    if isinstance(value, str):
        return _BEARER_RE.sub("Bearer [REDACTED]", value)
    return value


class PhiScrubbingFilter(logging.Filter):
    """Logging filter that redacts bearer tokens and sensitive extra fields."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _BEARER_RE.sub("Bearer [REDACTED]", record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = scrub_value(record.args)
            elif isinstance(record.args, tuple):
                record.args = tuple(scrub_value(a) for a in record.args)
        extra_data = getattr(record, "extra_data", None)
        if extra_data is not None:
            record.extra_data = scrub_value(extra_data)
        return True


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter with request IDs and no PHI."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "request_id": request_id_ctx.get(),
            "msg": record.getMessage(),
        }
        extra_data = getattr(record, "extra_data", None)
        if isinstance(extra_data, dict):
            payload["data"] = scrub_value(extra_data)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Error"
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Configure root logger with PHI scrubbing and JSON output."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(PhiScrubbingFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """Return a logger with the PHI scrubbing filter attached."""
    logger = logging.getLogger(name)
    if not any(isinstance(f, PhiScrubbingFilter) for f in logger.filters):
        logger.addFilter(PhiScrubbingFilter())
    return logger
