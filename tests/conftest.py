"""Shared test setup."""

import os
from functools import lru_cache

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.core import database, seed
from app.core.config import settings

# config.py loads .env over the terminal's values, so tracing must be switched off after that import.
# Tests would otherwise fill the monthly LangSmith limit with traces nobody reads.
os.environ["LANGSMITH_TRACING"] = "false"


_hash_once = lru_cache(seed.hash_password)


@pytest.fixture(autouse=True)
def no_llm_reranking(monkeypatch):
    """Retrieval tests run without the LLM reranker, so they stay fast and free.

    Reranking can only reorder or drop chunks that already passed the team check, never add
    one (tests/test_rerank.py proves this without an LLM), so isolation results do not depend
    on it. A test that wants the reranker passes rerank=True to get_retriever.
    """
    monkeypatch.setattr(settings, "retrieval_rerank", False)


@pytest.fixture(autouse=True)
def not_the_public_site(monkeypatch):
    """A developer's .env may say DEMO_LOGIN=true to try the sign-up; a test asks for it itself."""
    monkeypatch.setattr(settings, "demo_login", False)


@pytest.fixture(autouse=True)
def test_database(monkeypatch):
    """Every test gets its own empty in-memory database, so PostgreSQL is never needed or changed."""
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for module in (database, seed):
        monkeypatch.setattr(module, "get_engine", lambda: engine)
    yield engine
    engine.dispose()


@pytest.fixture
def demo_users(test_database):
    """The database with its tables and the six demo users."""
    seed.seed()


@pytest.fixture
def quick_demo_users(test_database, monkeypatch):
    """The same users for tests that are not about passwords: one slow hash is shared by all of them."""
    monkeypatch.setattr(seed, "hash_password", _hash_once)
    seed.seed()
