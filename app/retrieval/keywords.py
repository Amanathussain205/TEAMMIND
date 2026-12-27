"""Keyword search: how text is cut into words, and the BM25 index built from them."""

import re

from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

# Words, numbers, IDs with dashes or dots (SS-1207, v3.3) and hashtags (#DukaanDigital).
TOKEN_RE = re.compile(r"#?\w+(?:[-.]\w+)*")


def tokenize(text: str) -> list[str]:
    """Lowercased keyword tokens. Compound tokens are also split, so "SS-1207" matches "1207".

    "KI-304, #DukaanDigital" -> ["ki-304", "ki", "304", "#dukaandigital", "dukaandigital"]
    """
    tokens: list[str] = []
    for token in TOKEN_RE.findall(text.lower()):
        tokens.append(token)
        parts = [p for p in re.split(r"[-.#]", token) if p]
        if len(parts) > 1 or token.startswith("#"):
            tokens += parts
    return tokens


def keyword_index(chunks: list[Document]) -> BM25Okapi:
    """BM25 cannot be built from nothing, so without any chunk it gets one empty text."""
    return BM25Okapi([tokenize(c.page_content) for c in chunks] or [[""]])
