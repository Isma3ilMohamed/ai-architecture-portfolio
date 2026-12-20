"""Shared by build_capstone_pdf.py and build_capstone_slides.py: Chrome lookup, links, printing."""
from __future__ import annotations

import os
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GITHUB = "https://github.com/Isma3ilMohamed/ai-architecture-portfolio/blob/master/"

CHROME_CANDIDATES = [
    os.environ.get("CHROME", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    shutil.which("google-chrome") or "",
    shutil.which("chromium") or "",
]


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c and Path(c).exists():
            return c
    sys.exit("No Chrome or Chromium found; set CHROME to its binary.")


def absolute_links(html: str, src_dir: Path) -> str:
    """Relative links to repo files become GitHub links; images stay local file:// URLs."""
    base = src_dir.relative_to(REPO).as_posix()

    def href(m: re.Match) -> str:
        url = m.group(1)
        if re.match(r"^(https?:|mailto:|#)", url):
            return m.group(0)
        path, _, frag = url.partition("#")
        target = posixpath.normpath(posixpath.join(base, path))
        return f'href="{GITHUB}{target}{"#" + frag if frag else ""}"'

    def src(m: re.Match) -> str:
        url = m.group(1)
        if re.match(r"^(https?:|file:|data:)", url):
            return m.group(0)
        return f'src="{(src_dir / url).resolve().as_uri()}"'

    html = re.sub(r'href="([^"]+)"', href, html)
    return re.sub(r'src="([^"]+)"', src, html)


def print_pdf(html: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "document.html"
        page.write_text(html, encoding="utf-8")
        cmd = [find_chrome(), "--headless", "--disable-gpu", "--no-pdf-header-footer",
               "--allow-file-access-from-files", f"--print-to-pdf={out}", page.as_uri()]
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)


def render_pngs(pdf: Path, out_dir: Path, scale: float = 1.6) -> None:
    import pypdfium2 as pdfium

    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        doc[i].render(scale=scale).to_pil().save(out_dir / f"page-{i + 1}.png")


def finish(pdf: Path, low: int, high: int, png_dir: Path | None = None, scale: float = 1.6) -> int:
    """Print the page count, render PNGs if asked, and return the exit code."""
    from pypdf import PdfReader

    pages = len(PdfReader(str(pdf)).pages)
    print(f"{pdf.relative_to(REPO)}: {pages} pages")
    if png_dir:
        render_pngs(pdf, png_dir, scale)
        print(f"pages rendered to {png_dir}")
    if not low <= pages <= high:
        print(f"page count {pages} is outside {low}-{high}", file=sys.stderr)
        return 1
    return 0
