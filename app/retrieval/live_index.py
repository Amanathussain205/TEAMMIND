"""The search index of a live team: one ChromaDB collection per team, in the server's memory.

    PostgreSQL  = the archive: every document's text and vectors, kept for good
    Chroma      = the desk: a copy of one team's part, laid out for searching

The free host wipes its disk at every stop, so Chroma cannot be the archive. When a team asks its first
question, its collection is filled from PostgreSQL. The vectors are already stored there, so filling costs
no OpenAI call.

The copy must never be out of date, also when several servers run at once. Each organization therefore has a
version number in PostgreSQL that goes up in the same transaction as every document change. Each search
compares it with the version of the copy, and a copy with another number is replaced.
"""

import weakref
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from secrets import token_hex
from threading import Lock

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from rank_bm25 import BM25Okapi

from app.ingestion.private_store import documents_version, load_chunks
from app.retrieval.keywords import keyword_index

# Teams kept in memory. One full team (200,000 characters) needs a few megabytes; the longest unused goes first.
MAX_TEAMS = 40
# Chroma's index (HNSW) finds the nearest vectors by following links instead of comparing all of them. It can
# miss one; looking at 300 candidates instead of 100 makes that rare and costs a few milliseconds.
HNSW = {"hnsw:space": "cosine", "hnsw:construction_ef": 200, "hnsw:search_ef": 300}


@dataclass(eq=False)
class LiveTeam:
    """One team's documents at one moment, ready to search."""

    version: int
    chunks: list[Document]
    store: Chroma
    index: BM25Okapi


_teams: OrderedDict[tuple[str, str], LiveTeam] = OrderedDict()
_lock = Lock()


@lru_cache
def _client():
    return chromadb.EphemeralClient()


def _fill(space: str, team_id: str, version: int) -> LiveTeam:
    """Copy one team's chunks and vectors from PostgreSQL into a new collection."""
    chunks, vectors = load_chunks(space, team_id)
    client = _client()
    # A new name each time: a search that is still running keeps the old collection until it is done.
    name = f"{space}_{team_id}_{token_hex(4)}"
    collection = client.create_collection(name, metadata=HNSW, embedding_function=None)
    team = LiveTeam(version, chunks, Chroma(client=client, collection_name=name, create_collection_if_not_exists=False),
                    keyword_index(chunks))
    weakref.finalize(team, client.delete_collection, name).atexit = False  # when nobody uses this copy any more
    step = client.get_max_batch_size()
    for i in range(0, len(chunks), step):
        part = chunks[i:i + step]
        collection.add(ids=[c.id for c in part], embeddings=vectors[i:i + step], documents=[c.page_content for c in part],
                       metadatas=[c.metadata for c in part])
    return team


def live_team(space: str, team_id: str) -> LiveTeam:
    """The team's collection, filled or refreshed first if needed."""
    # The version is read before the documents. If someone changes a document in between, the copy is newer than
    # its number, and the next search only fills it once more. The other way round it could stay out of date.
    version = documents_version(space)
    key = space, team_id
    with _lock:
        team = _teams.get(key)
        if team is None or team.version != version:
            team = _teams[key] = _fill(space, team_id, version)
        _teams.move_to_end(key)
        while len(_teams) > MAX_TEAMS:
            _teams.popitem(last=False)
    return team


def forget(space: str) -> None:
    """Drop an organization's copies at once, when it is deleted."""
    with _lock:
        for key in [k for k in _teams if k[0] == space]:
            del _teams[key]
