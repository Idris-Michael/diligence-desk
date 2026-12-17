"""Split a parsed document into clause-sized chunks.

Pages are joined first and the split is made on clause headings, so a clause that runs across a
page break stays in one chunk (and records both pages). A long clause is split at its sub-clause
boundaries ("12.3 ..."), never mid-sentence. Chunk text is kept exactly as read, so a quote taken
from a chunk can be checked word for word against the document.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from diligence_desk.parse import ParsedDoc

# "12. TERMINATION", "12 TERMINATION FOR CONVENIENCE"
CLAUSE = re.compile(r"^(\d{1,2})\.?\s+([A-Z][A-Z0-9 ,'&/()\-]{2,})$")
# Unnumbered section headings: PARTIES, BACKGROUND, SCHEDULE 1, EXECUTED as a DEED ...
SECTION = re.compile(r"^(?:[A-Z][A-Z0-9 ,'&/()\-]{3,60}|SCHEDULE \d+.*|EXECUTED .*|IN WITNESS .*)$")
SUBCLAUSE = re.compile(r"^(\d{1,2}\.\d{1,2})\b")
MAX_CHARS = 1500
MIN_CHARS = 120

Span = tuple[int, int]  # [first line, end line)


class Chunk(BaseModel):
    ord: int
    clause_ref: str | None  # "12", "12.3" or "12.3-12.5"; None for unnumbered sections
    heading: str
    text: str
    page_start: int | None
    page_end: int | None


def _joined(doc: ParsedDoc) -> tuple[list[str], list[int | None]]:
    """All non-empty lines in order, and the page each came from."""
    lines: list[str] = []
    pages: list[int | None] = []
    for p in doc.pages:
        for ln in p.text.split("\n"):
            if ln.strip():
                lines.append(ln.strip())
                pages.append(p.number)
    return lines, pages


def _sections(lines: list[str]) -> list[tuple[str | None, str, Span]]:
    """(clause number, heading, line span) for each top-level section."""
    starts: list[tuple[str | None, str, int]] = []
    for i, ln in enumerate(lines):
        if m := CLAUSE.match(ln):
            starts.append((m.group(1), ln, i))
        elif SECTION.match(ln):
            starts.append((None, ln, i))
    if not starts or starts[0][2] != 0:
        starts.insert(0, (None, "Preamble", 0))
    ends = [s[2] for s in starts[1:]] + [len(lines)]
    raw = [(num, head, (s, e)) for (num, head, s), e in zip(starts, ends, strict=True)]
    # A heading with no body (a title wrapped over two lines, "AGREED TERMS") is folded into the
    # section after it: on its own it would take a retrieval slot and mean nothing.
    out: list[tuple[str | None, str, Span]] = []
    carry: int | None = None
    for k, (num, head, (s, e)) in enumerate(raw):
        s = carry if carry is not None else s
        if _size(lines, (s, e)) < MIN_CHARS and k < len(raw) - 1:  # the last section always stays
            carry = s
            continue
        carry = None
        out.append((num, head, (s, e)))
    return out


def _size(lines: list[str], span: Span) -> int:
    return sum(len(x) + 1 for x in lines[span[0] : span[1]])


def _split_lines(lines: list[str], span: Span) -> list[Span]:
    """Last resort for one over-long sub-clause: cut between lines."""
    out: list[Span] = []
    a, b = span
    while a < b:
        k, size = a, 0
        while k < b and (k == a or size + len(lines[k]) + 1 <= MAX_CHARS):
            size += len(lines[k]) + 1
            k += 1
        out.append((a, k))
        a = k
    return out


def _pieces(lines: list[str], span: Span) -> list[Span]:
    """Pack sub-clauses into pieces of at most MAX_CHARS, cutting only where a sub-clause starts."""
    start, end = span
    cuts = [i for i in range(start + 1, end) if SUBCLAUSE.match(lines[i])]
    units: list[Span] = []
    for a, b in zip([start, *cuts], [*cuts, end], strict=True):
        units += _split_lines(lines, (a, b)) if _size(lines, (a, b)) > MAX_CHARS else [(a, b)]
    out: list[Span] = []
    cur = units[0]
    for unit in units[1:]:
        # A clause heading never stands alone: it goes with its first sub-clause even past the limit.
        if _size(lines, (cur[0], unit[1])) <= MAX_CHARS or _size(lines, cur) < MIN_CHARS:
            cur = (cur[0], unit[1])
        else:
            out.append(cur)
            cur = unit
    out.append(cur)
    return out


def _ref(num: str | None, lines: list[str], span: Span) -> str | None:
    subs = [m.group(1) for ln in lines[span[0] : span[1]] if (m := SUBCLAUSE.match(ln))]
    if not subs:
        return num
    return subs[0] if len(subs) == 1 else f"{subs[0]}-{subs[-1]}"


def chunk_document(doc: ParsedDoc) -> list[Chunk]:
    lines, pages = _joined(doc)
    chunks: list[Chunk] = []
    for num, heading, section in _sections(lines):
        if section[0] == section[1]:
            continue
        for piece in _pieces(lines, section):
            spans = [p for p in pages[piece[0] : piece[1]] if p is not None]
            chunks.append(
                Chunk(
                    ord=len(chunks),
                    clause_ref=num if piece == section else _ref(num, lines, piece),
                    heading=heading,
                    text="\n".join(lines[piece[0] : piece[1]]),
                    page_start=min(spans) if spans else None,
                    page_end=max(spans) if spans else None,
                )
            )
    return chunks


def embedding_text(doc: ParsedDoc, c: Chunk) -> str:
    """What gets embedded: the chunk plus where it sits. A clause alone ("The Customer may terminate...")
    says nothing about which of 40 contracts it belongs to."""
    return f"{doc.title} | {c.heading}\n{c.text}"
