"""Thin API error helper. Errors never contain PHI (API_INTEGRATION.md Part C)."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


def api_error(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if extra:
        body["error"].update(extra)
    return HTTPException(status_code=status, detail=body["error"])


# Shared error codes
UNAUTHENTICATED = "unauthenticated"
FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
VALIDATION = "validation_error"
CONFLICT = "conflict"
RATE_LIMITED = "rate_limited"
