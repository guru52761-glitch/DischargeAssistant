"""Generates the synthetic demo discharge PDF (no real PHI).

    cd backend && .venv/bin/python scripts/make_sample_pdf.py [out.pdf]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.seed import SAMPLE_TEXT, _make_pdf  # noqa: E402


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("sample-discharge-summary.pdf")
    out.write_bytes(_make_pdf(SAMPLE_TEXT.split("\n")))
    print(f"wrote {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
