"""Read a Markdown file (.md) into sections, like the Word and PDF loaders.

Markdown is plain text with small marks: "# " starts a heading, "| a | b |" is a table row. This reads the
parts that matter for search and removes the marks, so sources show clean sentences. It needs no library.

- Every heading starts a section. Its name includes the headings above it ("Prices > Small shops"), because
  "Small shops" alone does not say what it is about.
- A comment (<!-- ... -->) is left out: people never see it on the finished page, so it could hide an order to an AI.
- A section with a line that starts with CONFIDENTIAL is confidential as a whole, as in a PDF. A heading that
  starts with it, or a line with only that word, covers everything below that heading too.
"""

import re
from collections.abc import Iterator

from langchain_core.documents import Document

from app.ingestion.loaders import make_section, table_lines

HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$")
UNDERLINE = re.compile(r" {0,3}(=+|-+)[ \t]*$")  # a line under a text makes it a heading
RULE = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
FENCE = re.compile(r"[ \t>]*(`{3,}|~{3,})(.*)$")
TABLE_LINE = re.compile(r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
ITEM = re.compile(r"[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+")
QUOTE = re.compile(r"[ \t]*>[ \t]?")
CELL_END = re.compile(r"(?<!\\)\|")
LINK = re.compile(r"(!?)\[([^\[\]\n]*)\]\(([^()\s]*)(?:\s+\"[^\"\n]*\")?\)")
# Stars also count inside a word ("ig**nore**"), as on the finished page, but not between digits (2*3*4).
STRONG = re.compile(r"(?<![\d*])(\*{1,3})(?=\S)([^*\n]+)(?<=\S)\1(?![\d*])|(?<!\w)(_{1,3})(?=\S)([^_\n]+)(?<=\S)\3(?!\w)")
ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>~])")
CODE = re.compile(r"`([^`]+)`")
PUT_AWAY = re.compile(r"\x00(\d+)\x00")
LINE_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
SECRET = re.compile(r"\W*CONFIDENTIAL\b", re.IGNORECASE)
ONLY_SECRET = re.compile(r"(?:[\w ]{0,30}:)?\W*CONFIDENTIAL\W*$", re.IGNORECASE)


def _plain(text: str) -> str:
    """The text as a reader sees it, without the marks. Text between `backticks` is code and stays as it is."""
    code: list[str] = []

    def put_away(match: re.Match) -> str:
        code.append(match[1])
        return f"\x00{len(code) - 1}\x00"  # an uploaded file never holds this character

    text = CODE.sub(put_away, text)
    text = LINK.sub(lambda m: m[2] if m[1] or m[2] == m[3] else f"{m[2]} ({m[3]})", text)
    for _ in range(3):  # bold inside italics, and the other way round
        text = STRONG.sub(lambda m: m[2] or m[4], text)
    text = ESCAPED.sub(r"\1", LINE_BREAK.sub(" ", text))
    return PUT_AWAY.sub(lambda m: code[int(m[1])], text)


def _without_comments(lines: list[str]) -> Iterator[tuple[str, bool]]:
    """Each line and whether it is code. Comments outside code are cut out."""
    fence, hidden = "", False
    for line in lines:
        mark = None if hidden else FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            else:
                yield line, True
            continue
        if mark and "`" not in mark[2]:
            fence = mark[1]
            continue
        shown = ""
        while line:
            before, found, line = line.partition("-->" if hidden else "<!--")
            shown += "" if hidden else before
            hidden = hidden != bool(found)
        yield shown, False


def _cells(line: str) -> list[str]:
    line = line.strip().removeprefix("|")
    line = line[:-1] if line.endswith("|") and not line.endswith("\\|") else line
    return [" ".join(_plain(cell).split()) for cell in CELL_END.split(line)]


def _blocks(text: str) -> Iterator[tuple[str, str, int]]:
    """(kind, text, level): headings with their level, paragraphs and tables, in order."""
    lines = list(_without_comments(text.splitlines()))
    waiting: list[tuple[str, bool]] = []  # the paragraph or list being read: one text per line, and whether it is code

    def paragraph() -> Iterator[tuple[str, str, int]]:
        # The marks go only now: a bold text may start on one line and end on the next.
        shown = [text if code else _plain(text) for text, code in waiting]
        body = "\n".join(text.rstrip() for text in shown if text.strip())
        waiting.clear()
        if body:
            yield "para", body, 0

    i, join = 0, False
    if lines and lines[0] == ("---", False):  # labels at the top of the file, between two lines of dashes
        end = next((n for n, line in enumerate(lines[1:50], start=1) if line == ("---", False)), 0)
        waiting += lines[1:end]
        yield from paragraph()
        i = end + 1 if end else 0
    # `join`: this line continues the sentence of the line before
    while i < len(lines):
        line, code = lines[i]
        following = lines[i + 1] if i + 1 < len(lines) else ("", True)
        i += 1
        if code:
            waiting.append((line, True))
            join = False
        elif heading := HEADING.match(line):
            yield from paragraph()
            yield "heading", _plain(heading[2] or "").strip(), len(heading[1])
            join = False
        elif join and len(waiting) == 1 and (under := UNDERLINE.match(line)) and not ITEM.match(waiting[0][0]):
            title, _ = waiting.pop()
            yield "heading", _plain(title), 1 if under[1][0] == "=" else 2
            join = False
        elif not line.strip() or RULE.match(line):
            yield from paragraph()
            join = False
        elif "|" in line and not following[1] and "|" in following[0] and TABLE_LINE.match(following[0]):
            yield from paragraph()
            rows, i = [_cells(line)], i + 1
            while i < len(lines) and not lines[i][1] and "|" in lines[i][0]:
                rows.append(_cells(lines[i][0]))
                i += 1
            if rows := table_lines(rows):
                yield "table", "\n".join(row.removeprefix(": ") for row in rows), 0  # a first column without a name
            join = False
        else:
            quoted = QUOTE.sub("", line, count=1) if QUOTE.match(line) else line
            clean = quoted.strip()
            if join and clean and not ITEM.match(quoted):
                waiting[-1] = (f"{waiting[-1][0]} {clean}", False)
            else:
                waiting.append((clean, False))
            join = bool(clean) and not line.endswith("  ")
    yield from paragraph()


def load_markdown(text: str, row: dict, intro_heading: str) -> Iterator[Document]:
    """One Document per heading that has text below it."""
    path: list[tuple[int, str]] = []
    buffer: list[tuple[str, str]] = []
    secret_from: int | None = None  # everything below a heading of this level is confidential; 0 is the whole file

    def flush() -> Iterator[Document]:
        nonlocal secret_from
        lines = [line for _, body in buffer for line in body.split("\n")]
        if secret_from is None and any(ONLY_SECRET.match(line) for line in lines):
            secret_from = path[-1][0] if path else 0
        if buffer:
            secret = secret_from is not None or any(SECRET.match(line) for line in lines)
            yield make_section(list(buffer), " > ".join(name for _, name in path) or intro_heading, row, secret)
        buffer.clear()

    for kind, body, level in _blocks(text):
        if kind != "heading":
            buffer.append((kind, body))
            continue
        yield from flush()
        path = [(above, name) for above, name in path if above < level]
        if secret_from is not None and secret_from >= level:
            secret_from = None
        if body:
            path.append((level, body))
        if secret_from is None and SECRET.match(body):
            secret_from = level
    yield from flush()
