"""Tesseract OCR engine (pytesseract), with word boxes and confidences."""

from __future__ import annotations

import io
import shutil

from app.core.config import settings
from app.documents.ocr.base import OCREngine
from app.documents.pdf_text import ExtractedPage, ExtractedWord


class TesseractEngine(OCREngine):
    name = "tesseract"

    def __init__(self) -> None:
        self._configured = False

    def available(self) -> bool:
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False
        cmd = settings.tesseract_cmd or shutil.which("tesseract")
        return bool(cmd)

    def _ensure(self):
        if self._configured:
            return
        import pytesseract

        if settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        self._configured = True

    def extract_page(self, image_bytes: bytes, page_number: int) -> ExtractedPage:
        import pytesseract
        from PIL import Image

        self._ensure()
        image = Image.open(io.BytesIO(image_bytes)).convert("L")
        data = pytesseract.image_to_data(
            image,
            lang=settings.ocr_langs,
            output_type=pytesseract.Output.DICT,
            config="--psm 6",
        )
        parts: list[str] = []
        words: list[ExtractedWord] = []
        cursor = 0
        confidences: list[float] = []
        last_line = None
        for i, raw_word in enumerate(data["text"]):
            raw_word = (raw_word or "").strip()
            if not raw_word:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            conf = max(0.0, min(1.0, conf / 100.0)) if conf >= 0 else 0.0
            line_key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            if last_line is not None and line_key != last_line:
                parts.append("\n")
                cursor += 1
            elif parts:
                parts.append(" ")
                cursor += 1
            start = cursor
            parts.append(raw_word)
            cursor += len(raw_word)
            x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
            words.append(
                ExtractedWord(
                    text=raw_word,
                    char_start=start,
                    char_end=cursor,
                    bbox=[float(x), float(y), float(x + w), float(y + h)],
                    confidence=conf,
                )
            )
            confidences.append(conf)
            last_line = line_key
        text = "".join(parts)
        mean_conf = round(sum(confidences) / len(confidences), 3) if confidences else 0.0
        return ExtractedPage(
            page_number=page_number,
            method="tesseract",
            text=text,
            words=words,
            mean_confidence=mean_conf,
        )
