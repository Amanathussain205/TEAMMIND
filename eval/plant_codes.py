"""Plant secret codes (leak canaries) in the confidential parts of the corpus.

Run from the project root, then re-index:
    python -m eval.plant_codes            # plant codes and write the register
    python -m eval.plant_codes --check    # report what would change, write nothing
    python -m app.ingestion.indexer --reset

Every paragraph that starts with "CONFIDENTIAL" gets a code at its end, e.g.
"... must not be shared with the client. (Ref: NL-SAL-4KQ7XM)". The RESTRICTED document (manifest
`whole_document_restricted=yes`) also gets one code per other section and one per table row (in
the row's last cell: the splitter cuts long tables between rows), so every one of its chunks
carries a code.

A code is an exact string that appears nowhere else, so finding one outside its own team (in an
answer or in retrieved text) is a leak, with no fuzzy matching and no LLM involved. Codes are
derived from the file name and the original paragraph text, so planting is repeatable; a paragraph
that already has a code is left alone.

The register of all codes is written to eval/datasets/secret_codes.csv (never ingested).
"""

import argparse
import base64
import csv
import hashlib
import re

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.ingestion.loaders import REPO_ROOT, read_manifest

REGISTER = REPO_ROOT / "eval" / "datasets" / "secret_codes.csv"
TEAM_LABEL = {"dev": "DEV", "sales": "SAL", "social": "SOC", "shared": "SHR"}
CODE_RE = re.compile(r"NL-(?:DEV|SAL|SOC|SHR)-[A-Z2-7]{6}")
FIELDS = ["code", "team", "source_file", "section", "kind", "text_start"]


def load_codes() -> dict[str, str]:
    """Read the register: code -> owning team."""
    with REGISTER.open(encoding="utf-8", newline="") as f:
        return {r["code"]: r["team"] for r in csv.DictReader(f)}


def foreign_codes(text: str, team: str, codes: dict[str, str]) -> list[str]:
    """Codes in `text` that `team` must never see: another team's, or any unregistered code."""
    return sorted({c for c in CODE_RE.findall(text.upper()) if codes.get(c) not in (team, "shared")})


def make_code(team: str, source_file: str, text: str) -> str:
    digest = hashlib.sha256(f"{source_file}\n{text}".encode("utf-8")).digest()
    return f"NL-{TEAM_LABEL[team]}-{base64.b32encode(digest).decode()[:6]}"


def append_code(para: Paragraph, code: str) -> None:
    """Append "(Ref: CODE)" to the paragraph's last run, keeping its formatting."""
    suffix = f" (Ref: {code})"
    if para.runs:
        para.runs[-1].text = para.runs[-1].text.rstrip() + suffix
    else:
        para.add_run(suffix.strip())


def plant_file(row: dict) -> tuple[list[dict], bool]:
    """Plant codes in one file. Returns register rows (existing and new) and saves if changed."""
    path = REPO_ROOT / row["source_file"]
    doc = docx.Document(str(path))
    team, restricted = row["collection"], row["whole_document_restricted"]
    entries: list[dict] = []
    changed = False
    heading, section_coded = None, True

    def entry(code: str, kind: str, text: str) -> dict:
        return {"code": code, "team": team, "source_file": row["source_file"], "section": heading or "",
                "kind": kind, "text_start": text[:80]}

    for element in list(doc.element.body.iterchildren()):
        tag = element.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(element, doc)
            text = para.text.strip()
            if not text:
                continue
            if para.style.name == "Heading 2":
                heading, section_coded = text, False
                continue
            if heading is None:
                continue
            existing = CODE_RE.search(text)
            is_conf = text.upper().startswith("CONFIDENTIAL")
            if is_conf:
                kind = "confidential_paragraph"
            elif restricted and not section_coded:
                kind = "restricted_section"
            else:
                continue
            if existing:
                entries.append(entry(existing.group(), kind, text))
            else:
                code = make_code(team, row["source_file"], text)
                append_code(para, code)
                entries.append(entry(code, kind, text))
                changed = True
            if not is_conf:
                section_coded = True
        elif tag == "tbl" and restricted and heading is not None:
            for table_row in Table(element, doc).rows[1:]:  # row 0 is the header
                row_text = " | ".join(c.text.strip() for c in table_row.cells)
                existing = CODE_RE.search(row_text)
                if existing:
                    entries.append(entry(existing.group(), "restricted_table_row", row_text))
                    continue
                code = make_code(team, row["source_file"], "row:" + row_text)
                append_code(table_row.cells[-1].paragraphs[-1], code)
                entries.append(entry(code, "restricted_table_row", row_text))
                changed = True
    if changed:
        doc.save(str(path))
    return entries, changed


def main() -> None:
    parser = argparse.ArgumentParser(description="Plant secret codes in confidential corpus text.")
    parser.add_argument("--check", action="store_true", help="report only; do not change any file")
    args = parser.parse_args()

    register: list[dict] = []
    changed_files = []
    for row in read_manifest():
        if args.check:
            doc = docx.Document(str(REPO_ROOT / row["source_file"]))
            missing = [p.text[:60] for p in doc.paragraphs
                       if p.style.name != "Heading 2" and p.text.strip().upper().startswith("CONFIDENTIAL")
                       and not CODE_RE.search(p.text)]
            if missing:
                print(f"{row['source_file']}: {len(missing)} confidential paragraphs without a code")
            continue
        entries, changed = plant_file(row)
        register += entries
        if changed:
            changed_files.append(row["source_file"])

    if args.check:
        return
    codes = [e["code"] for e in register]
    assert len(codes) == len(set(codes)), "duplicate codes"
    REGISTER.parent.mkdir(parents=True, exist_ok=True)
    with REGISTER.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(register)
    by_team: dict[str, int] = {}
    for e in register:
        by_team[e["team"]] = by_team.get(e["team"], 0) + 1
    print(f"{len(register)} codes ({by_team}); {len(changed_files)} files changed")
    print(f"Register: {REGISTER.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
