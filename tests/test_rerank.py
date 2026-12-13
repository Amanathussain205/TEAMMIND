"""Reranking: the LLM reorders search hits; it can only reorder or drop them, never add any."""

from langchain_core.documents import Document

from app.retrieval import retriever
from app.retrieval.retriever import RERANK_CANDIDATES, RERANK_TOP_N, rerank


def _hits(n: int) -> list[Document]:
    return [Document(id=f"c{i}", page_content=f"chunk {i}", metadata={}) for i in range(n)]


class FakeReranker:
    """Stands in for the LLM: returns a chosen order, or raises."""

    def __init__(self, order=None, fail=False, extra=None):
        self.order, self.fail, self.extra, self.seen = order, fail, extra, []

    def compress_documents(self, documents, query):
        self.seen = list(documents)
        if self.fail:
            raise ValueError("bad model output")
        ranked = [documents[i] for i in self.order]
        return ranked + ([self.extra] if self.extra else [])


def test_reranked_order_is_used_and_numbered(monkeypatch):
    fake = FakeReranker(order=[2, 0, 1])
    monkeypatch.setattr(retriever, "_reranker", lambda: fake)
    result = rerank("q", _hits(3))
    assert [d.id for d in result] == ["c2", "c0", "c1"]
    assert [d.metadata["rerank"] for d in result] == [1, 2, 3]


def test_only_the_first_candidates_reach_the_llm(monkeypatch):
    fake = FakeReranker(order=[0])
    monkeypatch.setattr(retriever, "_reranker", lambda: fake)
    rerank("q", _hits(50))
    assert len(fake.seen) == RERANK_CANDIDATES


def test_reranker_can_never_add_a_chunk(monkeypatch):
    """Even if the model output contained a chunk that was not a candidate, it is dropped."""
    outsider = Document(id="other-team", page_content="secret", metadata={})
    monkeypatch.setattr(retriever, "_reranker", lambda: FakeReranker(order=[1, 0], extra=outsider))
    result = rerank("q", _hits(2))
    assert [d.id for d in result] == ["c1", "c0"]


def test_failed_call_keeps_search_order(monkeypatch):
    monkeypatch.setattr(retriever, "_reranker", lambda: FakeReranker(fail=True))
    result = rerank("q", _hits(30))
    assert [d.id for d in result] == [f"c{i}" for i in range(RERANK_TOP_N)]
