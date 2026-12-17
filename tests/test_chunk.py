"""Chunks must keep a clause whole (even across a page break) so a quote can be cited from one chunk,
and must never cut a long clause mid-sentence."""

from __future__ import annotations

from diligence_desk.chunk import MAX_CHARS, chunk_document, embedding_text
from diligence_desk.citations import quote_in_text
from diligence_desk.parse import Page, ParsedDoc


def _doc(*pages: str, numbered: bool = True) -> ParsedDoc:
    return ParsedDoc(
        doc_id="C01",
        amends=None,
        file_name="C01_x.pdf",
        sha256="0" * 64,
        format="pdf",
        title="SUPPLY AGREEMENT",
        pages=[Page(number=i + 1 if numbered else None, text=t) for i, t in enumerate(pages)],
    )


BODY = (
    "The Customer may terminate this Agreement by written notice if the Supplier commits a material breach."
)


def test_clause_split_across_a_page_break_stays_in_one_chunk() -> None:
    doc = _doc(
        "SUPPLY AGREEMENT\nPARTIES\n(1) Brindlecote Automation Ltd and (2) a supplier, each a party to this Agreement.\n"
        "12. TERMINATION\n12.1 The Customer may terminate this Agreement by written",
        "notice if the Supplier commits a material breach.\n13. NOTICES\n13.1 Notices must be in writing and "
        "delivered by hand or by recorded post to the registered office.",
    )
    chunks = chunk_document(doc)
    term = next(c for c in chunks if c.heading == "12. TERMINATION")
    assert quote_in_text(BODY, term.text)
    assert (term.page_start, term.page_end) == (1, 2)
    assert term.clause_ref == "12"


def test_heading_only_sections_are_folded_into_the_next() -> None:
    doc = _doc(
        "SUPPLY AGREEMENT\nAGREED TERMS\n1. DEFINITIONS\n1.1 In this Agreement the following words have "
        "the meanings given to them below, unless the context requires otherwise."
    )
    chunks = chunk_document(doc)
    assert len(chunks) == 1
    assert chunks[0].heading == "1. DEFINITIONS"
    assert chunks[0].text.startswith("SUPPLY AGREEMENT\nAGREED TERMS")


def test_no_line_is_ever_lost() -> None:
    # Found by the ingest test: a short final section was folded "forward" into nothing.
    for text in (
        "DEED OF AMENDMENT\n1. AMENDMENT\n1.1 Clause 4 is amended.",
        "SUPPLY AGREEMENT\nPARTIES\nShort.\n1. TERM\n1.1 Three years.\nEXECUTED by the parties",
        "Just one line with no heading at all",
    ):
        doc = _doc(text)
        assert "\n".join(c.text for c in chunk_document(doc)) == "\n".join(
            ln.strip() for ln in text.split("\n") if ln.strip()
        )


def test_long_clause_is_cut_only_at_sub_clauses() -> None:
    subs = "\n".join(
        f"9.{i} " + "Each party shall comply with all applicable laws in performing it. " * 6
        for i in range(1, 9)
    )
    chunks = chunk_document(_doc(f"9. COMPLIANCE\n{subs}"))
    assert len(chunks) > 1
    assert all(len(c.text) <= MAX_CHARS + 200 for c in chunks)
    assert all(c.text.split("\n")[0].startswith(("9. COMPLIANCE", "9.")) for c in chunks)
    assert chunks[1].clause_ref is not None and chunks[1].clause_ref.startswith("9.")


def test_one_huge_sub_clause_is_split_by_lines() -> None:
    lines = "\n".join("A long line of contract text that keeps going and going." for _ in range(80))
    chunks = chunk_document(_doc(f"4. FEES\n4.1 The fees are:\n{lines}"))
    assert len(chunks) >= 3
    assert all(len(c.text) <= MAX_CHARS + 120 for c in chunks)


def test_docx_chunks_have_no_page_numbers_and_embedding_text_names_the_contract() -> None:
    doc = _doc(
        "1. TERM\n1.1 This Agreement starts on the Effective Date and continues for three years.",
        numbered=False,
    )
    c = chunk_document(doc)[0]
    assert (c.page_start, c.page_end) == (None, None)
    assert embedding_text(doc, c).startswith("SUPPLY AGREEMENT | 1. TERM\n")
