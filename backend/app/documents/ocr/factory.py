"""Selects the OCR engine from configuration, degrading gracefully in dev."""

from __future__ import annotations

from app.core.config import settings
from app.core.logging import get_logger
from app.documents.ocr.base import OCREngine
from app.documents.ocr.tesseract import TesseractEngine

logger = get_logger("ocr")


class NoopEngine(OCREngine):
    """Used when no OCR engine is installed; scanned pages come back empty."""

    name = "none"

    def extract_page(self, image_bytes: bytes, page_number: int):
        from app.documents.pdf_text import ExtractedPage

        return ExtractedPage(
            page_number=page_number, method="tesseract", text="", words=[], mean_confidence=0.0
        )


def get_ocr_engine() -> OCREngine:
    if settings.ocr_engine == "paddleocr":
        from app.documents.ocr.paddle import PaddleEngine

        paddle = PaddleEngine()
        if paddle.available():
            return paddle
        logger.warning("ocr.paddle_missing falling back to tesseract")
    tesseract = TesseractEngine()
    if tesseract.available():
        return tesseract
    logger.warning("ocr.tesseract_missing scanned pages will have no text")
    return NoopEngine()
