"""OCR engine interface (NFR-6: swappable via configuration)."""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.documents.pdf_text import ExtractedPage


class OCREngine(ABC):
    name: str = "base"

    @abstractmethod
    def extract_page(self, image_bytes: bytes, page_number: int) -> ExtractedPage:
        """Run OCR on one page image and return text + word boxes + confidence."""

    def available(self) -> bool:  # pragma: no cover - trivial
        return True
