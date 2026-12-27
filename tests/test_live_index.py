"""The ChromaDB collection of a live team: filled from PostgreSQL, never out of date, never shared.

Offline and free: fake embeddings and an in-memory database.
"""

import gc

import numpy as np
import pytest
from langchain_core.documents import Document

from app.core.config import settings
from app.retrieval import live_index, retriever
from app.retrieval.live_index import live_team
from app.retrieval.retriever import get_retriever
from tests.helpers import clear_caches, client, use_temporary_index, visitor
from tests.test_private_space import add, user_of

pytestmark = pytest.mark.usefixtures("quick_demo_users")


@pytest.fixture(autouse=True)
def public_site(tmp_path, monkeypatch):
    use_temporary_index(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "demo_login", True)
    yield
    live_index._teams.clear()
    clear_caches()


def names() -> set[str]:
    gc.collect()
    return {c.name for c in live_index._client().list_collections()}


def found(who, question="bakery", **options) -> list[str]:
    user = user_of(who)
    return [d.page_content for d in get_retriever(user.team_id, space=user.space, **options).invoke(question)]


def test_each_team_of_each_organization_has_its_own_collection():
    one, two = visitor("ayesha"), visitor("ayesha")
    add(one, blocks=(("Normal", "Our bakery opens at seven."),))
    add(two, blocks=(("Normal", "Our bakery opens at nine."),))
    assert "seven" in str(found(one)) and "nine" not in str(found(one))
    assert "nine" in str(found(two)) and "seven" not in str(found(two))
    spaces = [user_of(one).space, user_of(two).space]
    assert found(visitor("bilal", current=one)) == []  # the same organization, another team
    assert [sum(n.startswith(f"{space}_sales_") for n in names()) for space in spaces] == [1, 1]
    for space in spaces:
        stored = live_team(space, "sales").store.get()["metadatas"]
        assert {(m["space"], m["collection"]) for m in stored} == {(space, "sales")}


def test_every_change_is_found_by_the_next_search():
    who = visitor("ayesha")
    assert found(who) == []
    source = add(who, blocks=(("Normal", "Our bakery opens at seven."),)).json()["source"]
    assert "seven" in str(found(who))
    add(who, blocks=(("Normal", "Our bakery opens at nine."),))
    assert "nine" in str(found(who)) and "seven" not in str(found(who))
    assert client.patch("/documents", json={"source": source, "date": "2026-01-01", "old": True}, headers=who).status_code < 300
    assert found(who) == [] and "nine" in str(found(who, include_superseded=True))
    client.delete("/documents", params={"source": source}, headers=who)
    assert found(who, include_superseded=True) == []


def test_an_unchanged_team_is_not_loaded_again(monkeypatch):
    who = visitor("ayesha")
    add(who)
    loads = []
    load = live_index.load_chunks
    monkeypatch.setattr(live_index, "load_chunks", lambda *args: loads.append(args) or load(*args))
    for _ in range(3):
        assert found(who)
    assert len(loads) == 1


def test_another_server_notices_the_change(monkeypatch):
    """Two servers have two memories. Here the second one's copy is put back after the change."""
    who = visitor("ayesha")
    add(who, blocks=(("Normal", "Our bakery opens at seven."),))
    found(who)
    copy = dict(live_index._teams)
    add(who, blocks=(("Normal", "Our bakery opens at nine."),))
    live_index._teams.clear()
    live_index._teams.update(copy)
    assert "nine" in str(found(who))


def test_old_copies_are_removed_but_not_while_a_search_uses_them(monkeypatch):
    monkeypatch.setattr(live_index, "MAX_TEAMS", 1)
    who = visitor("ayesha")
    add(who)
    space = user_of(who).space
    busy = live_team(space, "sales")
    other = visitor("bilal")
    add(other)
    found(other)  # pushes the first team out
    assert busy.store.get()["ids"]  # the running search can finish
    del busy
    assert not any(n.startswith(space) for n in names())


def test_nothing_stays_in_memory_when_the_organization_is_deleted():
    who = visitor("ayesha")
    add(who)
    found(who)
    space = user_of(who).space
    assert client.delete("/auth/organization", headers=who).status_code == 204
    assert not any(n.startswith(space) for n in names())


def test_chroma_finds_what_comparing_every_vector_finds(monkeypatch):
    """The largest team we allow has a few hundred chunks. Compare Chroma with the exact answer."""
    random = np.random.default_rng(7)
    vectors = random.normal(size=(400, 256)).astype(np.float32)
    chunks = [Document(id=str(i), page_content=f"piece {i}", metadata={"space": "v-x", "collection": "dev",
              "doc_status": "superseded" if i % 5 == 0 else "current"}) for i in range(len(vectors))]
    monkeypatch.setattr(live_index, "load_chunks", lambda space, team: (chunks, vectors))
    monkeypatch.setattr(live_index, "documents_version", lambda space: 1)
    search = get_retriever("dev", space="v-x", hybrid=False, parent="chunk")
    search._live = live_team("v-x", "dev")
    right = 0
    for _ in range(50):
        query = random.normal(size=256)
        exact = vectors @ query / (np.linalg.norm(vectors, axis=1) * np.linalg.norm(query))
        best = [str(i) for i in np.argsort(-exact) if i % 5][:retriever.CANDIDATES]
        hits = search._vector_hits(query.tolist(), retriever.CANDIDATES)
        assert all(abs(h.metadata["score"] - exact[int(h.id)]) < 0.001 for h in hits)
        right += len(set(best) & {h.id for h in hits})
    assert right >= 0.995 * 50 * retriever.CANDIDATES
