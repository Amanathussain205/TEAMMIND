"""Parent-document retrieval: search on chunks, return whole documents rebuilt in reading order."""

from langchain_core.documents import Document

from app.retrieval.retriever import assemble_document, get_retriever
from eval.run_eval import model_context


def _chunk(section_index: int, chunk_index: int, section: str, body: str) -> Document:
    metadata = {"document_title": "Doc", "section": section, "section_index": section_index,
                "chunk_index": chunk_index, "chunk_id": f"d::s{section_index:03d}::c{chunk_index:02d}"}
    return Document(page_content=f"Document: Doc\nSection: {section}\n\n{body}", metadata=metadata)


CHUNKS = [_chunk(1, 1, "Two", "two-b"), _chunk(0, 0, "One", "one"), _chunk(1, 0, "Two", "two-a")]


def test_document_is_rebuilt_in_reading_order_with_one_line_per_section():
    assert assemble_document(CHUNKS) == "Document: Doc\n\nSection: One\none\n\nSection: Two\ntwo-a\ntwo-b"


def test_judge_sees_the_whole_document_the_model_saw():
    chunks = {c.metadata["chunk_id"]: c for c in CHUNKS}
    source = {"chunk_id": "d::s001::c00", "chunk_ids": ["d::s000::c00", "d::s001::c00", "d::s001::c01"],
              "illustrative": False}
    assert model_context([source], chunks) == "[1]\n" + assemble_document(CHUNKS)


def test_live_parent_search_returns_whole_documents():
    """Uses the built index: the February calendar comes back whole, with its Feb 16 rows."""
    docs = get_retriever("social", k=3, parent="document").invoke("What is scheduled on February 16, 2027?")
    assert 0 < len(docs) <= 3
    assert len({d.metadata["source"] for d in docs}) == len(docs), "one result per document"
    calendar = next(d for d in docs if "Content_Calendar" in d.metadata["source"])
    assert "Date: Feb 16; Platform: TikTok" in calendar.page_content
    assert len(calendar.metadata["chunk_ids"]) > 1
    assert all(d.metadata["collection"] in {"social", "shared"} for d in docs)


def test_chunk_mode_still_returns_chunks():
    docs = get_retriever("social", k=5, parent="chunk").invoke("What is scheduled on February 16, 2027?")
    assert len(docs) == 5 and all(d.metadata["chunk_ids"] == [d.metadata["chunk_id"]] for d in docs)
