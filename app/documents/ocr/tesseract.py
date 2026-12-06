from __future__ import annotations

import io

import pytesseract
from PIL import Image

from app.core.config import get_settings
from app.documents.ocr.base import OCRResult, OCRWord


class TesseractOCREngine:
    """Tesseract OCR wrapper returning text, character offsets, word boxes, and confidence."""

    method_name = "tesseract"

    def __init__(self) -> None:
        settings = get_settings()
        if settings.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
        self.langs = settings.ocr_langs

    def extract_from_image_bytes(self, image_bytes: bytes) -> OCRResult:
        from app.documents.pdf_text import DocumentReadError

        image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        try:
            data = pytesseract.image_to_data(
                image, lang=self.langs, output_type=pytesseract.Output.DICT
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise DocumentReadError(
                "This file needs OCR, but Tesseract OCR is not installed on the server "
                "(set TESSERACT_CMD). Upload a text-based PDF or TXT file, or paste the text instead."
            ) from exc
        except pytesseract.TesseractError as exc:
            raise DocumentReadError("OCR could not read this image. Try a clearer scan.") from exc

        words: list[OCRWord] = []
        parts: list[str] = []
        cursor = 0
        confidences: list[float] = []

        n = len(data.get("text", []))
        for i in range(n):
            word_text = (data["text"][i] or "").strip()
            if not word_text:
                continue
            conf_raw = float(data["conf"][i])
            conf = max(0.0, min(1.0, conf_raw / 100.0)) if conf_raw >= 0 else 0.0
            confidences.append(conf)

            if parts:
                parts.append(" ")
                cursor += 1
            start = cursor
            parts.append(word_text)
            cursor += len(word_text)
            x0 = float(data["left"][i])
            y0 = float(data["top"][i])
            x1 = x0 + float(data["width"][i])
            y1 = y0 + float(data["height"][i])
            words.append(
                OCRWord(
                    text=word_text,
                    char_start=start,
                    char_end=cursor,
                    bbox=[x0, y0, x1, y1],
                    confidence=round(conf, 3),
                )
            )

        mean_conf = round(sum(confidences) / len(confidences), 3) if confidences else 0.0
        return OCRResult(text="".join(parts), words=words, mean_confidence=mean_conf)
