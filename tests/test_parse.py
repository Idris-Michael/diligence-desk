"""Every data-room format must come out as text, and a scan must be marked as OCR'd with its
confidence, so later steps can treat it with suspicion."""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from diligence_desk.parse import doc_ids, parse_file, rapid_ocr

CLAUSE = "This Agreement is governed by the law of England and Wales."


def _pdf(path: Path, *pages: str) -> Path:
    c = Canvas(str(path), pagesize=A4)
    for text in pages:
        y = 800
        for line in text.split("\n"):
            c.drawString(60, y, line)
            y -= 16
        c.drawString(60, 30, "Synthetic document for software testing. All parties are fictional.")
        c.showPage()
    c.save()
    return path


def _scan(path: Path, text: str) -> Path:
    img = Image.new("L", (1240, 400), 255)
    ImageDraw.Draw(img).text((40, 150), text, fill=0, font=ImageFont.load_default(size=34))
    img.save(path, format="PDF", resolution=150)
    return path


def test_text_pdf_keeps_pages_and_drops_the_running_footer(tmp_path: Path) -> None:
    doc = parse_file(
        _pdf(tmp_path / "C03_Supply.pdf", "SUPPLY AGREEMENT\n1. TERM", f"15. GOVERNING LAW\n{CLAUSE}"),
        ocr=lambda _: pytest.fail("a text PDF must not be OCR'd"),
    )
    assert (doc.doc_id, doc.format, doc.title, len(doc.pages)) == ("C03", "pdf", "SUPPLY AGREEMENT", 2)
    assert CLAUSE in doc.pages[1].text
    assert "Synthetic document" not in doc.pages[0].text


def test_docx_is_one_unnumbered_page(tmp_path: Path) -> None:
    d = Document()
    for line in ("LEASE", "1. TERM", CLAUSE):
        d.add_paragraph(line)
    d.save(str(tmp_path / "C04_Lease.docx"))
    doc = parse_file(tmp_path / "C04_Lease.docx")
    assert doc.format == "docx" and doc.pages[0].number is None and CLAUSE in doc.pages[0].text


def test_scan_goes_to_ocr_and_records_confidence(tmp_path: Path) -> None:
    seen: list[tuple[int, int]] = []

    def fake_ocr(img: Image.Image) -> tuple[str, float]:
        seen.append(img.size)
        return f"1. GOVERNING LAW\n{CLAUSE}", 0.81

    doc = parse_file(_scan(tmp_path / "C05_Scan.pdf", CLAUSE), ocr=fake_ocr, ocr_scale=2.0)
    assert doc.format == "scan" and doc.ocr_pages == 1 and len(seen) == 1
    assert doc.pages[0].ocr and doc.pages[0].ocr_min_score == 0.81


def test_real_ocr_reads_a_rendered_clause(tmp_path: Path) -> None:
    doc = parse_file(_scan(tmp_path / "C06_Scan.pdf", CLAUSE), ocr=rapid_ocr, ocr_scale=1.0)
    assert "England and Wales" in doc.pages[0].text
    assert doc.pages[0].ocr_min_score is not None and doc.pages[0].ocr_min_score > 0.5


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("C07_Logistics.pdf", ("C07", None)),
        ("C31-A1_Deed-of-Amendment.pdf", ("C31-A1", "C31")),
    ],
)
def test_index_numbers(name: str, expected: tuple[str, str | None]) -> None:
    assert doc_ids(name) == expected


def test_files_outside_the_index_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="index number"):
        doc_ids("final_v2.pdf")
    blank = tmp_path / "C09_Blank.pdf"
    Image.new("L", (200, 200), 255).save(blank, format="PDF")
    with pytest.raises(ValueError, match="no text"):
        parse_file(blank, ocr=lambda _: ("", 0.0))
