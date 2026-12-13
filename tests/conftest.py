"""Shared test setup."""

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def no_llm_reranking(monkeypatch):
    """Retrieval tests run without the LLM reranker, so they stay fast and free.

    Reranking can only reorder or drop chunks that already passed the team check, never add
    one (tests/test_rerank.py proves this without an LLM), so isolation results do not depend
    on it. A test that wants the reranker passes rerank=True to get_retriever.
    """
    monkeypatch.setattr(settings, "retrieval_rerank", False)
