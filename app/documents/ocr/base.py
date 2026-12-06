from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class OCRWord:
    text: str
    char_start: int
    char_end: int
    bbox: list[float]  # [x0, y0, x1, y1]
    confidence: float


@dataclass
class OCRResult:
    text: str
    words: list[OCRWord]
    mean_confidence: float


class OCREngine(Protocol):
    """Pluggable OCR engine interface."""

    method_name: str

    def extract_from_image_bytes(self, image_bytes: bytes) -> OCRResult: ...
