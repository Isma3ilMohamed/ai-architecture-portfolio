"""Build capstone/walkthrough-slides.pdf from capstone/walkthrough-slides.html.

The HTML holds one <section class="slide"> per slide, 1280 x 720 px, and headless Google Chrome
prints one PDF page per slide. Relative repo links become absolute GitHub links in the PDF only.
Exits 1 outside 8-10 pages. Setup is the same as for build_capstone_pdf.py:

    tools/.venv/bin/python tools/build_capstone_slides.py [--png DIR]

--png DIR also renders every slide to DIR/page-N.png for a visual check.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pdf_common import REPO, absolute_links, finish, print_pdf

SRC = REPO / "capstone" / "walkthrough-slides.html"
OUT = REPO / "capstone" / "walkthrough-slides.pdf"
PAGES_MIN, PAGES_MAX = 8, 10


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--png", type=Path, help="also render each slide to this folder")
    args = ap.parse_args()

    print_pdf(absolute_links(SRC.read_text(encoding="utf-8"), SRC.parent), OUT)
    return finish(OUT, PAGES_MIN, PAGES_MAX, args.png, scale=4 / 3)  # 1 px in the PNG = 1 CSS px


if __name__ == "__main__":
    sys.exit(main())
