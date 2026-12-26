"""Save one answer as a Word document, for example a follow-up email draft."""

import re
from io import BytesIO

import docx
from docx.shared import Pt

from app.rag.passages import CITATION

BOLD = re.compile(r"\*\*(.+?)\*\*")


def _add_text(paragraph, text: str) -> None:
    """Text with **bold** parts. Everything else is written literally."""
    for i, part in enumerate(BOLD.split(text)):
        if part:
            paragraph.add_run(part.replace("`", "")).bold = i % 2 == 1


def _is_table_line(line: str) -> bool:
    return line.startswith("|") and line.endswith("|") and len(line) > 2


def answer_to_docx(title: str, answer: str, sources: list[dict]) -> bytes:
    """The answer without its [1] marks, then the documents it used."""
    document = docx.Document()
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    document.add_heading(title, level=1)

    table: list[list[str]] = []

    def flush_table() -> None:
        if table:
            width = max(map(len, table))
            grid = document.add_table(rows=0, cols=width, style="Table Grid")
            for row in table:
                for cell, text in zip(grid.add_row().cells, row):
                    _add_text(cell.paragraphs[0], text)
            table.clear()

    for line in CITATION.sub("", answer).splitlines():
        line = line.strip()
        if _is_table_line(line):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-+:?", c) for c in cells):
                table.append(cells)
            continue
        flush_table()
        if not line:
            continue
        if heading := re.match(r"(#{1,4})\s+(.*)", line):
            document.add_heading(heading[2].replace("**", ""), level=2)
        elif bullet := re.match(r"[-*•]\s+(.*)", line):
            _add_text(document.add_paragraph(style="List Bullet"), bullet[1])
        elif number := re.match(r"\d+[.)]\s+(.*)", line):
            _add_text(document.add_paragraph(style="List Number"), number[1])
        else:
            _add_text(document.add_paragraph(), line)
    flush_table()

    used = list(dict.fromkeys(s["document_title"] for s in sources if s.get("cited")))
    if used:
        document.add_heading("Sources", level=2)
        for name in used:
            document.add_paragraph(name, style="List Bullet")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()
