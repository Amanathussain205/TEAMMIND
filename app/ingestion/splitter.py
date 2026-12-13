"""Split loaded sections into retrieval chunks with stable IDs.

Paragraph text is split by size. Tables are table-aware: a table is never mixed with
paragraph text, a table that fits TABLE_CHUNK_SIZE stays whole in one chunk, and a
longer table is split only between rows. Every table chunk starts with the table's
intro line (the paragraph just before it), so rows keep their context. Each row
already carries its column headers ("Status: Pending"), see `_table_lines` in loaders.py.
"""

from collections import defaultdict

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_SIZE = 800
CHUNK_OVERLAP = 150
MIN_BODY_SIZE = 200
# Fits the largest table in the corpus (about 2,900 characters, 14 rows) with its header and intro.
TABLE_CHUNK_SIZE = 3500
# Paragraphs first, then table rows / lines, then sentences, then words.
SEPARATORS = ["\n\n", "\n", ". ", " ", ""]


def _header(metadata: dict) -> str:
    return f"Document: {metadata['document_title']}\nSection: {metadata['section']}\n\n"


def _prose_splitter(body_size: int, chunk_overlap: int) -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=body_size,
        chunk_overlap=min(chunk_overlap, body_size // 4),
        separators=SEPARATORS,
        keep_separator="end",
    )


def _table_pieces(caption: str | None, rows: list[str], size: int, splitter: RecursiveCharacterTextSplitter) -> list[str]:
    """Whole table if it fits; otherwise groups of whole rows, each starting with the caption.
    Only a single row longer than the budget is cut, by the prose splitter."""
    lead = f"{caption}\n" if caption else ""
    budget = max(size - len(lead), MIN_BODY_SIZE)
    pieces: list[str] = []
    group: list[str] = []
    for row in rows:
        if len(row) > budget:
            if group:
                pieces.append(lead + "\n".join(group))
                group = []
            pieces += [lead + part for part in splitter.split_text(row)]
        elif group and len("\n".join(group + [row])) > budget:
            pieces.append(lead + "\n".join(group))
            group = [row]
        else:
            group.append(row)
    if group:
        pieces.append(lead + "\n".join(group))
    return pieces


def _split_body(
    blocks: list[tuple[str, str]], body_size: int, table_size: int, chunk_overlap: int
) -> list[str]:
    """Split one section's blocks in order: paragraph runs by size, tables by rows."""
    splitter = _prose_splitter(body_size, chunk_overlap)
    pieces: list[str] = []
    prose: list[str] = []
    caption: str | None = None

    def flush_prose():
        if prose:
            pieces.extend(splitter.split_text("\n".join(prose)))
            prose.clear()

    for kind, text in blocks:
        if kind == "table":
            if caption is not None:
                prose.pop()  # the intro line moves into the table chunk instead of standing alone
            flush_prose()
            pieces += _table_pieces(caption, text.split("\n"), table_size, splitter)
            caption = None
        else:
            prose.append(text)
            caption = text
    flush_prose()
    return pieces


def split_documents(
    documents: list[Document],
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
    table_chunk_size: int = TABLE_CHUNK_SIZE,
) -> list[Document]:
    """Split each section, repeat its header on every chunk and give every chunk a fixed ID.

    The ID is `<source>::s<section number>::c<chunk number>`, so re-indexing the same
    files produces the same IDs and overwrites chunks instead of duplicating them.
    Sections without `metadata["blocks"]` (not from the DOCX loader) are split as plain text.
    """
    chunks: list[Document] = []
    section_counter: dict[str, int] = defaultdict(int)

    for document in documents:
        metadata = {k: v for k, v in document.metadata.items() if k != "blocks"}
        header = _header(metadata)
        blocks = document.metadata.get("blocks") or [("para", document.page_content.removeprefix(header))]

        # The header is added back to every chunk, so the body gets what is left of the budget.
        body_size = max(chunk_size - len(header), MIN_BODY_SIZE)
        table_size = max(table_chunk_size - len(header), MIN_BODY_SIZE)
        pieces = [p.strip() for p in _split_body(blocks, body_size, table_size, chunk_overlap) if p.strip()]

        source = metadata["source"]
        section_index = section_counter[source]
        section_counter[source] += 1

        for chunk_index, piece in enumerate(pieces):
            chunk_id = f"{source}::s{section_index:03d}::c{chunk_index:02d}"
            chunk_metadata = {
                **metadata,
                "section_index": section_index,
                "chunk_index": chunk_index,
                "chunk_count": len(pieces),
                "chunk_id": chunk_id,
            }
            chunks.append(Document(id=chunk_id, page_content=header + piece, metadata=chunk_metadata))

    return chunks


if __name__ == "__main__":
    import sys
    from collections import Counter
    from pathlib import Path

    # Lets `python splitter.py` work from inside app/ingestion as well as from the project root.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from app.ingestion.loaders import load_corpus

    sections = list(load_corpus())
    chunks = split_documents(sections)
    sizes = [len(c.page_content) for c in chunks]
    ids = [c.metadata["chunk_id"] for c in chunks]

    print(f"Sections: {len(sections)}  ->  Chunks: {len(chunks)}")
    print("Per collection:", dict(Counter(c.metadata["collection"] for c in chunks)))
    print("Confidential chunks:", sum(c.metadata["confidential"] for c in chunks))
    print(f"Chunk size (chars): min {min(sizes)}, max {max(sizes)}, avg {sum(sizes) // len(sizes)}")
    print("Sections split into more than one chunk:", sum(1 for c in chunks if c.metadata["chunk_index"] == 1))
    print("All chunk IDs unique:", len(ids) == len(set(ids)))

    multi = next((c for c in chunks if c.metadata["chunk_index"] == 1), None)
    if multi:
        print("\n--- Example: second chunk of a split section ---")
        print(multi.metadata["chunk_id"])
        print(multi.page_content)
