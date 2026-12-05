"""PaddleOCR engine stub.

The library is heavy; it is only imported when OCR_ENGINE=paddleocr. Install with
`pip install ".[ocr]" paddleocr` and implement word-box mapping against your
installed PaddleOCR version before enabling it. Until then, configuration
falls back to Tesseract (see factory below).
"""

from __future__ import annotations

from app.core.config import settings
from app.documents.ocr.base import OCREngine
from app.documents.pdf_text import ExtractedPage


class PaddleEngine(OCREngine):
    name = "paddleocr"

    def available(self) -> bool:
        try:
            import paddleocr  # noqa: F401

            return True
        except ImportError:
            return False

    def extract_page(self, image_bytes: bytes, page_number: int) -> ExtractedPage:  # pragma: no cover
        import io

        import numpy as np
        from paddleocr import PaddleOCR
        from PIL import Image

        ocr = PaddleOCR(use_angle_cls=True, lang=settings.ocr_langs[:2], show_log=False)
        image = np.array(Image.open(io.BytesIO(image_bytes)).convert("RGB"))
        result = ocr.ocr(image, cls=True) or []
        from app.documents.pdf_text import ExtractedWord

        text_lines: list[str] = []
        words: list[ExtractedWord] = []
        cursor = 0
        confidences: list[float] = []
        for block in result:
            for line in block or []:
                box, (line_text, conf) = line
                if not line_text:
                    continue
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                start = cursor
                text_lines.append(line_text)
                cursor += len(line_text) + 1
                words.append(
                    ExtractedWord(
                        text=line_text,
                        char_start=start,
                        char_end=start + len(line_text),
                        bbox=[min(xs), min(ys), max(xs), max(ys)],
                        confidence=float(conf),
                    )
                )
                confidences.append(float(conf))
        return ExtractedPage(
            page_number=page_number,
            method="paddleocr",
            text="\n".join(text_lines),
            words=words,
            mean_confidence=round(sum(confidences) / len(confidences), 3) if confidences else 0.0,
        )
