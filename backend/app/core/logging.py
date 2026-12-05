"""Structured, PHI-free logging.

Rules (SECURITY.md §6): logs contain IDs and event names only — never document
text, names, medications, transcripts, or tokens. `scrub()` is the last line of
defence and is unit-tested.
"""

from __future__ import annotations

import logging
import re
import sys
from typing import Any

_SENSITIVE_PATTERNS = [
    re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),  # JWT
]

# Field names that must never appear as keys in structured log extras.
FORBIDDEN_LOG_KEYS = {
    "text",
    "document_text",
    "page_text",
    "content",
    "raw_text",
    "simplified_text",
    "medication",
    "medications",
    "full_name",
    "email",
    "phone",
    "password",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "transcript",
    "quoted_text",
    "comment",
}


def scrub(value: Any) -> str:
    """Remove obvious credential-like substrings from a log message."""
    out = str(value)
    for pattern in _SENSITIVE_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def safe_extra(extra: dict[str, Any]) -> dict[str, Any]:
    """Drop sensitive keys from structured extras instead of leaking them."""
    return {k: v for k, v in extra.items() if k.lower() not in FORBIDDEN_LOG_KEYS}


class _ScrubFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        record.msg = scrub(record.getMessage())
        record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s :: %(message)s")
    )
    handler.addFilter(_ScrubFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    for noisy in ("uvicorn.access",):
        logging.getLogger(noisy).setLevel("WARNING")


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def log_event(logger: logging.Logger, event: str, **fields: Any) -> None:
    """Log an event with scrubbed, PHI-free structured fields."""
    pairs = " ".join(f"{k}={scrub(v)}" for k, v in safe_extra(fields).items())
    logger.info("%s %s", event, pairs)
