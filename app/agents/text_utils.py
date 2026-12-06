"""Helpers shared by the agents: source anchoring and conservative date parsing."""

from __future__ import annotations

import re
from datetime import date

_MONTHS = {
    m: i
    for i, names in enumerate(
        [
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ],
        start=1,
    )
    for m in names
}
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))

ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
NUMERIC_DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
DMY_TEXT_RE = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I)
MDY_TEXT_RE = re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_date(text: str) -> tuple[date | None, bool]:
    """Find the first explicit calendar date in text.

    Returns (date, ambiguous). Numeric dates like 08/12/2026 are read day-first (Indian
    convention) and reported as ambiguous when both parts could be a month."""
    m = ISO_DATE_RE.search(text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3))), False
    m = DMY_TEXT_RE.search(text)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))), False
    m = MDY_TEXT_RE.search(text)
    if m:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(1).lower()], int(m.group(2))), False
    m = NUMERIC_DATE_RE.search(text)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        ambiguous = d <= 12 and mo <= 12 and d != mo
        return _safe_date(y, mo, d), ambiguous
    return None, False


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def anchor_quote(page_text: str, quote: str, taken: set[tuple[int, int]] | None = None) -> tuple[int, int] | None:
    """Locate `quote` in `page_text` and return exact (start, end) offsets.

    Tries an exact match, then case-insensitive, then whitespace-insensitive matching.
    Returns None when the quote is not present (i.e. it is not grounded in the source)."""
    quote = (quote or "").strip()
    if len(quote) < 3:
        return None
    taken = taken or set()

    def _first_free(pattern: re.Pattern[str]) -> tuple[int, int] | None:
        for m in pattern.finditer(page_text):
            span = (m.start(), m.end())
            if span not in taken:
                return span
        return None

    exact = _first_free(re.compile(re.escape(quote)))
    if exact:
        return exact
    ci = _first_free(re.compile(re.escape(quote), re.I))
    if ci:
        return ci
    tokens = quote.split()
    if not tokens:
        return None
    flexible = re.compile(r"\s+".join(re.escape(t) for t in tokens), re.I)
    return _first_free(flexible)
