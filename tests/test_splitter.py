"""Table-aware chunking: tables stay whole or split only between rows, with their intro line."""

from langchain_core.documents import Document

from app.ingestion.loaders import load_corpus
from app.ingestion.splitter import split_documents

CAPTION = "Status as of January 25, 2027."
ROWS = [f"ID: R-{i:02d}; Status: {'Pending' if i % 2 else 'Approved'}; Owner: Person {i}" for i in range(20)]


def _section(blocks: list[tuple[str, str]]) -> Document:
    metadata = {"source": "test.docx", "document_title": "Test Doc", "section": "Schedule", "collection": "dev",
                "confidential": False, "blocks": blocks}
    header = "Document: Test Doc\nSection: Schedule\n\n"
    return Document(page_content=header + "\n".join(t for _, t in blocks), metadata=metadata)


def _bodies(chunks: list[Document]) -> list[str]:
    return [c.page_content.split("\n\n", 1)[1] for c in chunks]


def test_small_table_is_one_chunk_with_its_intro():
    chunks = split_documents([_section([("para", "Some prose before."), ("para", CAPTION), ("table", "\n".join(ROWS[:5]))])])
    bodies = _bodies(chunks)
    assert bodies == ["Some prose before.", CAPTION + "\n" + "\n".join(ROWS[:5])]


def test_long_table_splits_between_rows_and_repeats_intro():
    chunks = split_documents([_section([("para", CAPTION), ("table", "\n".join(ROWS))])], table_chunk_size=400)
    bodies = _bodies(chunks)
    assert len(bodies) > 1
    rows_seen = []
    for body in bodies:
        lines = body.split("\n")
        assert lines[0] == CAPTION
        assert all(line in ROWS for line in lines[1:]), "a row was cut"
        rows_seen += lines[1:]
    assert rows_seen == ROWS, "every row exactly once, in order"


def test_prose_after_a_table_is_not_mixed_in():
    chunks = split_documents([_section([("table", "\n".join(ROWS[:3])), ("para", "Closing note.")])])
    assert _bodies(chunks) == ["\n".join(ROWS[:3]), "Closing note."]


def test_corpus_chunks_are_indexable():
    """Chroma only stores scalar metadata, so the loader's `blocks` list must never reach a chunk."""
    chunks = split_documents(list(load_corpus()))
    for chunk in chunks:
        assert "blocks" not in chunk.metadata
        assert all(isinstance(v, (str, int, float, bool)) for v in chunk.metadata.values()), chunk.id
    assert len({c.id for c in chunks}) == len(chunks)
    # Each corpus table fits TABLE_CHUNK_SIZE, so the week-3 calendar is one chunk with all 14 rows.
    week3 = [c for c in chunks if "Content_Calendar" in c.id and c.metadata["section"].startswith("Week 3 detailed schedule")]
    assert len(week3) == 1 and week3[0].page_content.count("Date: Feb") == 14
