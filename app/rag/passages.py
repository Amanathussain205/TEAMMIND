"""Find the exact words behind an answer, in code and without an LLM call.

The answering model reads whole documents and cites them as [1], [2]. For the reader we point
at the sentence in that document that shares the most words with the cited claim. The text is
copied from the document, never written by a model.
"""

import re

from app.retrieval.retriever import tokenize

CITATION = re.compile(r"(?:\s*\[\d+\])+")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9#\"'])")
COMMON = set(
    "a an the and or of to in on at by for from with as is are was were be been it its this that these those not no "
    "has have had will would can could should do does did you your we our they their he she per each".split()
)


def words(text: str) -> set[str]:
    return {t for t in tokenize(text) if t not in COMMON}


def claims_for(answer: str, number: int) -> list[str]:
    """The pieces of the answer that cite [number]: the text between the previous citation and this one."""
    claims, start = [], 0
    for match in CITATION.finditer(answer):
        if f"[{number}]" in match.group():
            claims.append(answer[start:match.start()].strip(" .\n"))
        start = match.end()
    return [c for c in claims if c]


def _overlap(claim: set[str], text: str) -> float:
    """Shared words; numbers, dates and codes count double. Slightly lower for long sentences."""
    found = words(text)
    shared = sum(2 if any(ch.isdigit() for ch in w) else 1 for w in claim & found)
    return shared - 0.01 * len(found)


def _with_neighbours(claim: set[str], passage: str, quote: str) -> str:
    """Extend the quote with the sentences beside it while they prove more of the claim (two or more
    words that the quote does not hold yet). Still one piece of text, copied from the document."""
    sentences = [m.span() for m in re.finditer(r"\S.*?(?=" + SENTENCE.pattern + r"|\s*$)", passage)]
    place = passage.find(quote)
    at = next((i for i, (start, _) in enumerate(sentences) if start == place), None)
    if not quote or at is None:
        return quote
    first = last = at
    known = words(quote)
    for step in (1, -1):
        i = at + step
        while 0 <= i < len(sentences):
            new = (words(passage[slice(*sentences[i])]) & claim) - known
            if len(new) < 2:
                break
            known |= new
            first, last = min(first, i), max(last, i)
            i += step
    return passage[sentences[first][0]:sentences[last][1]]


def best_passage(document: str, claims: list[str]) -> tuple[str, str, str]:
    """(section, passage, quote): the line that supports the claims best, and its best sentence.

    `document` is the text from `assemble_document` ("Section: ..." lines followed by the text).
    """
    claim = words(" ".join(claims))
    section, best, best_score = "", ("", "", ""), 0.0
    for line in document.split("\n"):
        if line.startswith("Section: "):
            section = line.removeprefix("Section: ")
            continue
        if not line.strip() or line.startswith("Document: "):
            continue
        for sentence in SENTENCE.split(line):
            score = _overlap(claim, sentence)
            if score > best_score:
                best, best_score = (section, line.strip(), sentence.strip()), score
    section, passage, quote = best
    return section, passage, _with_neighbours(claim, passage, quote)
