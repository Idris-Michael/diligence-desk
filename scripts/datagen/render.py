"""Turn each checked draft into the file a data room would hold: a text PDF, a Word document, or a
scan (an image-only PDF: rasterised, slightly skewed, noisy, no text layer, so ingest must OCR it).

Usage:  uv run --group datagen python scripts/datagen/render.py   -> data/room/
"""

from __future__ import annotations

import io
import json
import random
import re
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import pypdfium2 as pdfium
from docx import Document
from docx.shared import Pt
from PIL import Image, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from spec import file_name

SRC = Path("data/source")
ROOM = Path("data/room")
FOOTER = "Synthetic document for software testing. All parties are fictional."
HEADING = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+)?[A-Z][A-Z0-9 ,'&()/-]{2,}$"
)  # "12. TERMINATION", "SCHEDULE 1"
SCAN_DPI = 150


def _blocks(text: str) -> list[tuple[str, bool]]:
    """(line, is_heading) for each non-empty line."""
    return [(ln.strip(), bool(HEADING.match(ln.strip()))) for ln in text.splitlines() if ln.strip()]


def _footer(canvas: Canvas, doc: Any) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.drawString(20 * mm, 10 * mm, FOOTER)
    canvas.drawRightString(190 * mm, 10 * mm, f"Page {doc.page}")
    canvas.restoreState()


def pdf_bytes(title: str, text: str) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=title,
        author="Synthetic data room",
    )
    body = ParagraphStyle("body", fontName="Times-Roman", fontSize=10.5, leading=13.5, spaceAfter=5)
    head = ParagraphStyle("head", parent=body, fontName="Times-Bold", spaceBefore=6)
    story: list[Any] = [
        Paragraph(escape(title.upper()), ParagraphStyle("t", parent=head, fontSize=13)),
        Spacer(1, 6),
    ]
    story += [Paragraph(escape(line), head if is_head else body) for line, is_head in _blocks(text)]
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buf.getvalue()


def write_docx(path: Path, title: str, text: str) -> None:
    d = Document()
    d.core_properties.title = title
    d.core_properties.author = "Synthetic data room"
    style = d.styles["Normal"]
    style.font.name = "Times New Roman"
    style.font.size = Pt(11)
    d.add_paragraph().add_run(title.upper()).bold = True
    for line, is_head in _blocks(text):
        run = d.add_paragraph().add_run(line)
        run.bold = is_head
    d.sections[0].footer.paragraphs[0].text = FOOTER
    d.save(str(path))


def scan_pdf(pdf: bytes, seed: str) -> bytes:
    """Rasterise each page like an office scan: paper tone, a small skew, sparse specks, a slight blur,
    JPEG compression. No text layer."""
    rng = random.Random(seed)
    pages: list[Image.Image] = []
    for page in pdfium.PdfDocument(pdf):
        img = page.render(scale=SCAN_DPI / 72, grayscale=True).to_pil().convert("L")
        img = img.point(lambda v: min(v, 238))  # paper is never pure white
        img = img.rotate(rng.uniform(-1.2, 1.2), resample=Image.Resampling.BICUBIC, fillcolor=238)
        # Gaussian noise around 128; values under 55 are ~0.2% of pixels: dust, not sand.
        specks = Image.effect_noise(img.size, rng.uniform(22, 28)).point(lambda v: 0 if v < 55 else 255)
        img = Image.composite(img, specks, specks)
        img = img.filter(ImageFilter.GaussianBlur(rng.uniform(0.3, 0.6)))
        jpg = io.BytesIO()
        img.save(jpg, format="JPEG", quality=60)  # scanners save JPEG; Pillow embeds it in the PDF as-is
        pages.append(Image.open(io.BytesIO(jpg.getvalue())))
    out = io.BytesIO()
    pages[0].save(out, format="PDF", save_all=True, append_images=pages[1:], resolution=SCAN_DPI)
    return out.getvalue()


def render(doc: dict[str, Any], src: dict[str, Any]) -> Path:
    fmt = doc["format"]
    ext = "docx" if fmt == "docx" else "pdf"
    path = ROOM / file_name(doc["id"], src["title"], ext)
    if fmt == "docx":
        write_docx(path, src["title"], src["text"])
    else:
        data = pdf_bytes(src["title"], src["text"])
        path.write_bytes(scan_pdf(data, doc["id"]) if fmt == "scan" else data)
    return path


def main() -> int:
    spec = json.loads(Path("data/spec.json").read_text(encoding="utf-8"))
    ROOM.mkdir(parents=True, exist_ok=True)
    for old in ROOM.iterdir():  # the room is a build output: rebuild it whole
        old.unlink()
    missing = []
    for doc in [*spec["contracts"], *spec["amendments"]]:
        src_path = SRC / f"{doc['id']}.json"
        if not src_path.exists():
            missing.append(doc["id"])
            continue
        print(render(doc, json.loads(src_path.read_text(encoding="utf-8"))).name)
    if missing:
        print(f"MISSING drafts (not rendered): {', '.join(missing)}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
