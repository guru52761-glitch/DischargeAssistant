"""Text extraction with PyMuPDF: embedded text when a page has enough of it,
otherwise fall back to OCR (see ocr/). Produces the canonical page text that
source spans index into (DATABASE_SCHEMA.md §3 `document_pages`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pymupdf

MIN_DIGITAL_CHARS = 40  # pages with less text than this are treated as scans


@dataclass
class ExtractedWord:
    text: str
    char_start: int
    char_end: int
    bbox: list[float]
    confidence: float = 1.0


@dataclass
class ExtractedPage:
    page_number: int
    method: str  # pymupdf_text | tesseract | paddleocr
    text: str
    words: list[ExtractedWord] = field(default_factory=list)
    mean_confidence: float | None = None
    image_png: bytes | None = None


def open_pdf(data: bytes) -> pymupdf.Document:
    """Open a PDF from bytes. Raises ValueError when the file is not readable."""
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # corrupt or not a PDF
        raise ValueError("unreadable_pdf") from exc
    if doc.needs_pass:
        raise ValueError("password_protected_pdf")
    return doc


def render_page_png(page: pymupdf.Page, zoom: float = 2.0) -> bytes:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
    return pix.tobytes("png")


def extract_digital_page(page: pymupdf.Page, page_number: int) -> ExtractedPage:
    """Extract embedded text and word boxes, computing char offsets into the text."""
    raw = page.get_text("words")  # list of (x0,y0,x1,y1,word,block,line,word_no)
    parts: list[str] = []
    words: list[ExtractedWord] = []
    cursor = 0
    last_line_key = None
    for x0, y0, x1, y1, word, block, line, _wno in raw:
        line_key = (block, line)
        if last_line_key is not None and line_key != last_line_key:
            parts.append("\n")
            cursor += 1
        elif parts:
            parts.append(" ")
            cursor += 1
        word = word.strip()
        if not word:
            continue
        start = cursor
        parts.append(word)
        cursor += len(word)
        words.append(
            ExtractedWord(
                text=word,
                char_start=start,
                char_end=cursor,
                bbox=[round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                confidence=1.0,
            )
        )
        last_line_key = line_key
    text = "".join(parts)
    return ExtractedPage(page_number=page_number, method="pymupdf_text", text=text, words=words)


def parse_pdf(data: bytes, ocr_engine, max_pages: int, render_images: bool = True) -> list[ExtractedPage]:
    """Extract all pages. Falls back to OCR page-by-page for scan-like pages."""
    doc = open_pdf(data)
    try:
        if doc.page_count > max_pages:
            raise ValueError("too_many_pages")
        pages: list[ExtractedPage] = []
        for index in range(doc.page_count):
            page = doc[index]
            digital = extract_digital_page(page, index + 1)
            png = render_page_png(page) if render_images else None
            if len(digital.text.strip()) >= MIN_DIGITAL_CHARS:
                digital.image_png = png
                pages.append(digital)
                continue
            ocr_page = ocr_engine.extract_page(png or render_page_png(page), index + 1)
            ocr_page.image_png = png
            pages.append(ocr_page)
        return pages
    finally:
        doc.close()


def parse_image(data: bytes, ocr_engine) -> list[ExtractedPage]:
    """A JPEG/PNG upload is a single page read with OCR."""
    page = ocr_engine.extract_page(data, 1)
    page.image_png = data
    return [page]
