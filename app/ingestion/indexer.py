"""Embed the corpus chunks and store them in one Chroma collection per team."""

import ctypes
import shutil
import sys
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from threading import Lock

import chromadb
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_openai import OpenAIEmbeddings

from app.core.config import settings
from app.ingestion.loaders import REPO_ROOT, load_corpus
from app.ingestion.splitter import split_documents

# Manifest `collection` value -> Chroma collection name.
COLLECTIONS = {
    "shared": "shared",
    "dev": "team_dev",
    "sales": "team_sales",
    "social": "team_social",
}
# The index that goes online with the app (docs/DEPLOY.md).
PACKED_INDEX = REPO_ROOT / "deploy" / "index"


def chroma_path() -> str:
    """Chroma folder, resolved from the project root so it doesn't depend on where you run from."""
    path = Path(settings.chroma_dir)
    return str(path if path.is_absolute() else REPO_ROOT / path)


def get_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(model=settings.embedding_model, api_key=settings.openai_api_key)


_client_lock = Lock()


def give_chroma_room(files: int = 2048) -> None:
    """Allow more open files, because Chroma sizes its index cache from that limit.

    With Windows' normal limit (512), two teams' small collections can share one cache slot. Then one
    pushes the other out and that team's search fails with "Nothing found on disk". It happened in
    11 of 114 fresh four-team indexes, and in none with this limit (DECISIONS.md, 2026-12-26).
    """
    if sys.platform == "win32":
        ctypes.windll.msvcrt._setmaxstdio(files)  # 2048 is the most that is always allowed
    else:
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft != resource.RLIM_INFINITY and soft < files:
            most = files if hard == resource.RLIM_INFINITY else min(files, hard)
            resource.setrlimit(resource.RLIMIT_NOFILE, (most, hard))


@lru_cache
def _open_client(path: str):
    give_chroma_room()
    return chromadb.PersistentClient(path=path)


def get_client():
    """One Chroma connection per folder. The lock matters when the server starts: two first requests
    at the same moment would otherwise open the same folder twice."""
    with _client_lock:
        return _open_client(chroma_path())


def get_vector_store(collection_name: str, embeddings: OpenAIEmbeddings | None = None) -> Chroma:
    """Open (or create) one persistent Chroma collection.

    Uses cosine distance, so relevance scores run from 0 (unrelated) to 1 (identical).
    Chroma's default (L2) gives negative scores, which breaks a score threshold.
    """
    return Chroma(
        collection_name=collection_name,
        embedding_function=embeddings or get_embeddings(),
        client=get_client(),
        collection_metadata={"hnsw:space": "cosine"},
    )


def group_by_collection(chunks: list[Document]) -> dict[str, list[Document]]:
    groups: dict[str, list[Document]] = defaultdict(list)
    for chunk in chunks:
        key = chunk.metadata["collection"]
        if key not in COLLECTIONS:
            raise ValueError(f"Unknown collection '{key}' in {chunk.metadata['source']}")
        groups[COLLECTIONS[key]].append(chunk)
    return groups


def replace_document(chunks: list[Document], team_id: str) -> bool:
    """Store one uploaded document in its team's collection. Returns True if it replaced an older version.

    New chunks are written before old ones are removed, so a failed embedding call leaves
    the previous version in place.
    """
    sources = {chunk.metadata["source"] for chunk in chunks}
    if len(sources) != 1 or any(chunk.metadata["collection"] != team_id for chunk in chunks):
        raise ValueError("Expected the chunks of one document, all belonging to the uploading team")
    store = get_vector_store(COLLECTIONS[team_id])
    old_ids = set(store.get(where={"source": sources.pop()}, include=[])["ids"])
    new_ids = [chunk.id for chunk in chunks]
    store.add_documents(chunks, ids=new_ids)
    stale = old_ids - set(new_ids)
    if stale:
        store.delete(ids=list(stale))
    return bool(old_ids)


def index_corpus(reset: bool = False) -> dict[str, int]:
    """Load, split, embed and store the whole corpus. Returns chunk counts per collection.

    Chunks are written with their fixed IDs, so running this again overwrites them
    instead of adding duplicates. Use reset=True after removing or renaming files,
    so chunks that no longer exist are deleted too. A reset also removes uploaded documents
    from the index (their files stay in storage/uploads), which gives the eval a clean corpus.
    """
    chunks = split_documents(list(load_corpus()))
    groups = group_by_collection(chunks)
    embeddings = get_embeddings()

    counts: dict[str, int] = {}
    for name in COLLECTIONS.values():
        documents = groups.get(name, [])
        if not documents:
            raise ValueError(f"No chunks found for collection '{name}'")

        store = get_vector_store(name, embeddings)
        if reset:
            store.reset_collection()
        store.add_documents(documents, ids=[doc.id for doc in documents])

        stored = len(store.get(include=[])["ids"])
        if stored != len(documents):
            print(f"Warning: '{name}' holds {stored} chunks but the corpus has {len(documents)}. "
                  "These are uploads or old chunks; --reset removes both.")
        counts[name] = stored

    return counts


def pack_index() -> dict[str, int]:
    """Build a fresh index of the corpus alone in deploy/index, which goes online with the app.

    Built from nothing, so uploads in the local index can't get into it. Run it after every change to
    the corpus, loader or splitter, together with `--reset` (tests/test_deploy.py checks that it fits).
    """
    if PACKED_INDEX.exists():
        shutil.rmtree(PACKED_INDEX)
    settings.chroma_dir = str(PACKED_INDEX)
    return index_corpus()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Index the TeamMind corpus into Chroma.")
    parser.add_argument("--reset", action="store_true", help="empty each collection before indexing")
    parser.add_argument("--pack", action="store_true", help="build the clean index for the public site in deploy/index")
    args = parser.parse_args()

    counts = pack_index() if args.pack else index_corpus(reset=args.reset)
    print(f"Indexed into {chroma_path()}")
    for name, count in counts.items():
        print(f"  {name:<12} {count} chunks")
    print(f"  {'total':<12} {sum(counts.values())} chunks")
