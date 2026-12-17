"""Word-for-word citation checks. A quote counts only if it appears in the source text itself;
whitespace and typographic quotes/dashes are normalised (PDF and DOCX extraction rewrite them),
nothing else is."""

from __future__ import annotations

import re

_TYPO = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-"}  # curly quotes, dashes
_WS = re.compile(r"\s+")

MIN_QUOTE_CHARS = 20  # shorter "quotes" ("the Customer") match anywhere and prove nothing


def normalise(text: str) -> str:
    return _WS.sub(" ", text.translate(_TYPO)).strip()


def quote_in_text(quote: str, text: str) -> bool:
    q = normalise(quote)
    return len(q) >= MIN_QUOTE_CHARS and q in normalise(text)
