"""Read a data-room file into pages of text. A PDF page with no text layer is OCR'd; the lowest line
confidence is kept per page, so a doubtful scan can be sent to a person instead of being trusted."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Literal

import pypdfium2 as pdfium
from docx import Document as DocxDocument
from PIL import Image
from pydantic import BaseModel

# Data-room index numbers: "C16" for a contract, "C31-A1" for the first amendment to C31.
DOC_ID = re.compile(r"^(C\d{2})(?:-(A\d))?$")
MIN_TEXT_CHARS = 20  # a page with less extractable text than this is treated as a scan
# Running headers and footers repeat on every page and would pollute every chunk they land in.
BOILERPLATE = re.compile(r"^(?:Synthetic document for software testing\..*|Page \d+)$")

OcrFn = Callable[[Image.Image], tuple[str, float]]


class Page(BaseModel):
    number: int | None  # None for DOCX: Word files have no fixed pages
    text: str
    ocr: bool = False
    ocr_min_score: float | None = None


class ParsedDoc(BaseModel):
    doc_id: str
    amends: str | None
    file_name: str
    sha256: str
    format: Literal["pdf", "docx", "scan"]
    title: str
    pages: list[Page]

    @property
    def ocr_pages(self) -> int:
        return sum(p.ocr for p in self.pages)


def doc_ids(file_name: str) -> tuple[str, str | None]:
    """(doc_id, the contract it amends or None). Fails loud on a file outside the index scheme."""
    stem = Path(file_name).stem.split("_", 1)[0]
    m = DOC_ID.match(stem)
    if not m:
        raise ValueError(f"{file_name}: name does not start with a data-room index number like C07 or C31-A1")
    return stem, (m.group(1) if m.group(2) else None)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _clean(text: str) -> str:
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    return "\n".join(ln for ln in lines if not BOILERPLATE.match(ln.strip()))


@lru_cache(maxsize=1)
def _rapidocr() -> object:
    from rapidocr import RapidOCR  # imported lazily: loading the models takes a second

    return RapidOCR()


def rapid_ocr(img: Image.Image) -> tuple[str, float]:
    import numpy as np

    res = _rapidocr()(np.array(img.convert("RGB")))  # type: ignore[operator]
    txts: tuple[str, ...] = res.txts or ()
    scores: tuple[float, ...] = res.scores or ()
    return "\n".join(txts), (min(scores) if scores else 0.0)


def _pdf_pages(path: Path, ocr: OcrFn, ocr_scale: float) -> list[Page]:
    pages: list[Page] = []
    for i, page in enumerate(pdfium.PdfDocument(path), start=1):
        text = page.get_textpage().get_text_range()
        if len(text.strip()) >= MIN_TEXT_CHARS:
            pages.append(Page(number=i, text=_clean(text)))
            continue
        img = page.render(scale=ocr_scale, grayscale=True).to_pil()
        text, score = ocr(img)
        pages.append(Page(number=i, text=_clean(text), ocr=True, ocr_min_score=round(score, 3)))
    return pages


def _docx_pages(path: Path) -> list[Page]:
    doc = DocxDocument(str(path))
    return [Page(number=None, text=_clean("\n".join(p.text for p in doc.paragraphs)))]


def _title(pages: list[Page]) -> str:
    for p in pages:
        for line in p.text.split("\n"):
            if line.strip():
                return line.strip()[:200]
    return ""


def parse_file(path: Path, ocr: OcrFn = rapid_ocr, ocr_scale: float = 2.0) -> ParsedDoc:
    doc_id, amends = doc_ids(path.name)
    suffix = path.suffix.lower()
    if suffix == ".docx":
        pages, fmt = _docx_pages(path), "docx"
    elif suffix == ".pdf":
        pages = _pdf_pages(path, ocr, ocr_scale)
        fmt = "scan" if any(p.ocr for p in pages) else "pdf"
    else:
        raise ValueError(f"{path.name}: unsupported file type {suffix}")
    if not any(p.text.strip() for p in pages):
        raise ValueError(f"{path.name}: no text could be read, even by OCR")
    return ParsedDoc(
        doc_id=doc_id,
        amends=amends,
        file_name=path.name,
        sha256=sha256_file(path),
        format=fmt,
        title=_title(pages),
        pages=pages,
    )
