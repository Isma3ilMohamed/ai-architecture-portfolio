"""Build capstone/architecture-document.pdf from capstone/architecture-document.md.

Markdown goes to HTML with Python-Markdown (tables, fenced code), gets a small print stylesheet,
and is printed to PDF by headless Google Chrome (`--headless --print-to-pdf`). Chrome is used
instead of Playwright because it is already on the Mac this was built on and needs no browser
download. Set CHROME to point at another Chrome or Chromium binary.

Relative repo links become absolute GitHub links in the HTML only, so they work inside the PDF.
Images stay local files. The page count is checked with pypdf; the script exits 1 outside 6-8.

    python -m venv tools/.venv && tools/.venv/bin/pip install -r tools/requirements-docs.txt
    tools/.venv/bin/python tools/build_capstone_pdf.py [--png DIR]

--png DIR also renders every page to DIR/page-N.png (pypdfium2) for a visual check.
"""
from __future__ import annotations

import argparse
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown
from pypdf import PdfReader

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "capstone" / "architecture-document.md"
OUT = REPO / "capstone" / "architecture-document.pdf"
GITHUB = "https://github.com/Isma3ilMohamed/ai-architecture-portfolio/blob/master/"
PAGES_MIN, PAGES_MAX = 6, 8

CHROME_CANDIDATES = [
    os.environ.get("CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]

CSS = """
@page {
  size: A4;
  margin: 15mm 16mm 16mm 16mm;
  @bottom-center { content: counter(page) " / " counter(pages); font: 8pt Helvetica, Arial, sans-serif; color: #777; }
}
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: Helvetica, Arial, sans-serif; font-size: 10pt; line-height: 1.3; color: #1a1a1a; margin: 0; }
h1 { font-size: 19pt; margin: 0 0 1mm; }
h1 + p { font-size: 11.5pt; color: #333; margin: 0 0 1mm; }
h1 + p + p { font-size: 9pt; color: #555; margin: 0 0 3mm; padding-bottom: 2.5mm; border-bottom: 1px solid #ccc; }
h2 { font-size: 13.5pt; margin: 5mm 0 1.5mm; padding-bottom: 0.8mm; border-bottom: 1.5px solid #2f5d8a; color: #1f3f60;
     break-after: avoid; page-break-after: avoid; }
h3 { font-size: 11pt; margin: 3.5mm 0 1mm; color: #1f3f60; break-after: avoid; page-break-after: avoid; }
p { margin: 0 0 1.6mm; }
ul, ol { margin: 0 0 1.8mm; padding-left: 5mm; }
li { margin: 0 0 0.6mm; }
table { border-collapse: collapse; width: 100%; margin: 1mm 0 2.5mm; font-size: 9pt; line-height: 1.25; }
th, td { border: 0.5px solid #c8c8c8; padding: 0.7mm 1.4mm; text-align: left; vertical-align: top; }
th { background: #eef2f6; font-weight: bold; }
tr { break-inside: avoid; page-break-inside: avoid; }
img { width: 100%; display: block; margin: 1mm 0 1.5mm; break-inside: avoid; }
p:has(> img) { break-inside: avoid; margin: 0; }
code { font-family: Menlo, Consolas, monospace; font-size: 8.6pt; }
pre { background: #f4f4f4; padding: 1.5mm 2.5mm; margin: 0 0 2mm; break-inside: avoid; }
pre code { font-size: 8.6pt; }
a { color: #1f5a96; text-decoration: none; }
p.details { font-size: 8.8pt; color: #444; margin-top: 0.5mm; }
h2 + p, h3 + p, h3 + ul, h2 + ul, h3 + table, h2 + table { break-before: avoid; page-break-before: avoid; }
"""


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c and Path(c).exists():
            return c
    sys.exit("No Chrome or Chromium found; set CHROME to its binary.")


def absolute_links(html: str) -> str:
    """Relative links to repo files become GitHub links; images stay local file:// URLs."""

    def href(m: re.Match) -> str:
        url = m.group(1)
        if re.match(r"^(https?:|mailto:|#)", url):
            return m.group(0)
        path, _, frag = url.partition("#")
        target = posixpath.normpath(posixpath.join("capstone", path))
        return f'href="{GITHUB}{target}{"#" + frag if frag else ""}"'

    def src(m: re.Match) -> str:
        url = m.group(1)
        if re.match(r"^(https?:|file:|data:)", url):
            return m.group(0)
        return f'src="{(SRC.parent / url).resolve().as_uri()}"'

    html = re.sub(r'href="([^"]+)"', href, html)
    return re.sub(r'src="([^"]+)"', src, html)


def build_html() -> str:
    text = SRC.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code"])
    body = body.replace("<p>Details:", '<p class="details">Details:')
    body = absolute_links(body)
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f"<title>Nabd: Architecture Document</title><style>{CSS}</style></head>"
            f"<body>{body}</body></html>")


def print_pdf(html: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "document.html"
        page.write_text(html, encoding="utf-8")
        cmd = [find_chrome(), "--headless", "--disable-gpu", "--no-pdf-header-footer",
               "--allow-file-access-from-files", f"--print-to-pdf={out}", page.as_uri()]
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)


def render_pngs(pdf: Path, out_dir: Path) -> None:
    import pypdfium2 as pdfium

    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        doc[i].render(scale=1.6).to_pil().save(out_dir / f"page-{i + 1}.png")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--png", type=Path, help="also render each page to this folder")
    args = ap.parse_args()

    print_pdf(build_html(), OUT)
    pages = len(PdfReader(str(OUT)).pages)
    print(f"{OUT.relative_to(REPO)}: {pages} pages")
    if args.png:
        render_pngs(OUT, args.png)
        print(f"pages rendered to {args.png}")
    if not PAGES_MIN <= pages <= PAGES_MAX:
        print(f"page count {pages} is outside {PAGES_MIN}-{PAGES_MAX}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
