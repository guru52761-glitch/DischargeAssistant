from __future__ import annotations

import io
from dataclasses import dataclass

try:
    import pymupdf as fitz  # PyMuPDF >= 1.24
except ImportError:  # pragma: no cover - older PyMuPDF
    import fitz  # type: ignore[no-redef]
from PIL import Image

from app.core.config import get_settings
from app.documents.ocr.base import OCREngine, OCRWord
from app.documents.ocr.tesseract import TesseractOCREngine

ALLOWED_MIME_TYPES = {"application/pdf", "image/jpeg", "image/png", "text/plain"}
MIN_TEXT_CHARS = 30


class DocumentReadError(ValueError):
    """Raised with a patient-friendly message when a document cannot be read."""


@dataclass
class ExtractedPage:
    page_number: int
    extraction_method: str
    text: str
    words: list[dict]
    mean_confidence: float | None
    image_bytes: bytes


def decode_text_document(data: bytes) -> str | None:
    """Return the text of a plain-text upload, or None if it is not plain text."""
    if b"\x00" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return None
    text: str | None = None
    for encoding in ("utf-8-sig", "utf-16") if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        return None
    sample = text[:4096]
    printable = sum(1 for ch in sample if ch.isprintable() or ch in "\r\n\t\f")
    if printable / max(1, len(sample)) < 0.95:
        return None
    return text.replace("\r\n", "\n").replace("\r", "\n")


def detect_mime_type(data: bytes, filename: str | None = None) -> str | None:
    """Validate file magic bytes against the allowed MIME type list."""
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if filename is None or filename.lower().endswith((".txt", ".text")):
        if decode_text_document(data) is not None:
            return "text/plain"
    return None


def get_ocr_engine() -> OCREngine:
    settings = get_settings()
    if settings.ocr_engine == "tesseract":
        return TesseractOCREngine()
    return TesseractOCREngine()


def extract_document_pages(
    data: bytes,
    mime_type: str,
    ocr_engine: OCREngine | None = None,
) -> list[ExtractedPage]:
    """Extract text, character offsets, word boxes, and page images from PDF or image."""
    settings = get_settings()
    pages: list[ExtractedPage] = []

    if mime_type == "text/plain":
        text = decode_text_document(data) or ""
        chunks = [c for c in text.split("\f") if c.strip()] or [text]
        if len(chunks) > settings.max_pages:
            raise DocumentReadError(f"Document exceeds the maximum of {settings.max_pages} pages")
        if len(text.strip()) < MIN_TEXT_CHARS:
            raise DocumentReadError("The text is too short to be a discharge summary")
        for idx, chunk in enumerate(chunks, start=1):
            pages.append(
                ExtractedPage(
                    page_number=idx,
                    extraction_method="text_input",
                    text=chunk,
                    words=[],
                    mean_confidence=1.0,
                    image_bytes=b"",
                )
            )
        return pages

    if mime_type == "application/pdf":
        # Open PDF without executing any embedded JS
        try:
            pdf_doc = fitz.open(stream=data, filetype="pdf")
        except Exception as exc:
            raise DocumentReadError("This PDF could not be opened. Try re-exporting or re-scanning it.") from exc
        with pdf_doc as pdf:
            if pdf.needs_pass:
                raise DocumentReadError("This PDF is password-protected. Upload an unlocked copy.")
            if len(pdf) > settings.max_pages:
                raise DocumentReadError(f"PDF exceeds the maximum of {settings.max_pages} pages")
            for idx, page in enumerate(pdf, start=1):
                pix = page.get_pixmap(dpi=150)
                img_bytes = pix.tobytes("png")
                raw_text = page.get_text("text") or ""
                stripped = raw_text.strip()
                if len(stripped) >= 20:
                    word_tuples = page.get_text("words") or []
                    words_json: list[dict] = []
                    cursor = 0
                    for w in word_tuples:
                        w_text = str(w[4])
                        pos = raw_text.find(w_text, cursor)
                        if pos == -1:
                            pos = cursor
                        end = pos + len(w_text)
                        cursor = end
                        words_json.append(
                            {
                                "text": w_text,
                                "char_start": pos,
                                "char_end": end,
                                "bbox": [round(float(w[0]), 2), round(float(w[1]), 2), round(float(w[2]), 2), round(float(w[3]), 2)],
                                "confidence": 1.0,
                            }
                        )
                    pages.append(
                        ExtractedPage(
                            page_number=idx,
                            extraction_method="pymupdf_text",
                            text=raw_text,
                            words=words_json,
                            mean_confidence=1.0,
                            image_bytes=img_bytes,
                        )
                    )
                else:
                    engine = ocr_engine or get_ocr_engine()
                    ocr_res = engine.extract_from_image_bytes(img_bytes)
                    pages.append(
                        ExtractedPage(
                            page_number=idx,
                            extraction_method=engine.method_name,
                            text=ocr_res.text,
                            words=[_word_to_dict(w) for w in ocr_res.words],
                            mean_confidence=ocr_res.mean_confidence,
                            image_bytes=img_bytes,
                        )
                    )
    else:
        # Image upload (JPEG / PNG) with decompression-bomb guard
        Image.MAX_IMAGE_PIXELS = 40_000_000
        with Image.open(io.BytesIO(data)) as img:
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="PNG")
            img_bytes = buf.getvalue()
        engine = ocr_engine or get_ocr_engine()
        ocr_res = engine.extract_from_image_bytes(img_bytes)
        pages.append(
            ExtractedPage(
                page_number=1,
                extraction_method=engine.method_name,
                text=ocr_res.text,
                words=[_word_to_dict(w) for w in ocr_res.words],
                mean_confidence=ocr_res.mean_confidence,
                image_bytes=img_bytes,
            )
        )

    return pages


def _word_to_dict(w: OCRWord) -> dict:
    return {
        "text": w.text,
        "char_start": w.char_start,
        "char_end": w.char_end,
        "bbox": w.bbox,
        "confidence": w.confidence,
    }
