"""get_retriever(team_id): the single entry point to a team's Chroma collections.

A team searches its own collection plus `shared`, and nothing else. Superseded
documents are left out unless asked for. Every result carries its relevance score.

Parent-document retrieval (`parent="document"`, the default from RETRIEVAL_PARENT):
search still runs on the small chunks, which keeps it precise, but each result is the
whole document a matching chunk came from, rebuilt in order from all its chunks. The
`k` best documents are returned, ranked by their best chunk. With `parent="chunk"` the
`k` best chunks are returned as they are.
"""

from functools import lru_cache

from langchain_chroma import Chroma
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict

from app.core.config import settings
from app.ingestion.indexer import COLLECTIONS, get_embeddings, get_vector_store

TEAMS = {"dev", "sales", "social"}
SHARED = "shared"
NOT_SUPERSEDED = {"doc_status": {"$ne": "superseded"}}
PARENT_MODES = {"chunk", "document"}
# Parent mode: chunks searched per collection before they are grouped into documents.
CANDIDATES = 20


def chunk_body(chunk: Document) -> str:
    """A chunk's text without its "Document: ... / Section: ..." header."""
    header = f"Document: {chunk.metadata['document_title']}\nSection: {chunk.metadata['section']}\n\n"
    return chunk.page_content.removeprefix(header)


def assemble_document(chunks: list[Document]) -> str:
    """Rebuild one document's text from its chunks, in reading order, one "Section:" line per section.

    Shared with the eval runner, so the faithfulness judge sees exactly the text the model saw.
    """
    ordered = sorted(chunks, key=lambda c: (c.metadata["section_index"], c.metadata["chunk_index"]))
    parts = [f"Document: {ordered[0].metadata['document_title']}"]
    section = None
    for chunk in ordered:
        if chunk.metadata["section_index"] != section:
            section = chunk.metadata["section_index"]
            parts.append(f"\nSection: {chunk.metadata['section']}")
        parts.append(chunk_body(chunk))
    return "\n".join(parts)


@lru_cache
def _store(collection_name: str) -> Chroma:
    """Open each collection once and reuse it."""
    return get_vector_store(collection_name, _embeddings())


@lru_cache
def _embeddings():
    return get_embeddings()


class TeamRetriever(BaseRetriever):
    """Searches one team's collection plus `shared`, merged by relevance score."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    team_id: str
    k: int = 5
    include_superseded: bool = False
    parent: str = "chunk"

    @property
    def allowed_collections(self) -> set[str]:
        return {self.team_id, SHARED}

    def _search(self, query: str, k: int) -> list[Document]:
        """The k best chunks per allowed collection, merged, best first, each with its score."""
        where = None if self.include_superseded else NOT_SUPERSEDED
        scored: list[tuple[Document, float]] = []
        for key in sorted(self.allowed_collections):
            scored += _store(COLLECTIONS[key]).similarity_search_with_relevance_scores(query, k=k, filter=where)
        scored.sort(key=lambda pair: pair[1], reverse=True)
        for doc, score in scored:
            doc.metadata["score"] = round(score, 4)
        return [doc for doc, _ in scored]

    def _check(self, docs: list[Document]) -> list[Document]:
        # Second line of defence: a chunk from another team must never come back.
        for doc in docs:
            if doc.metadata.get("collection") not in self.allowed_collections:
                raise PermissionError(
                    f"Team '{self.team_id}' received a chunk from '{doc.metadata.get('collection')}'"
                )
        return docs

    def _parent_documents(self, hits: list[Document]) -> list[Document]:
        """Group chunk hits by source file and return the k best files, each rebuilt whole."""
        best: dict[str, Document] = {}
        for hit in hits:  # best first, so the first hit per file is its best chunk
            best.setdefault(hit.metadata["source"], hit)
        parents = []
        for source, top in list(best.items())[: self.k]:
            store = _store(COLLECTIONS[top.metadata["collection"]])
            got = store.get(where={"source": source}, include=["documents", "metadatas"])
            chunks = self._check([Document(page_content=text, metadata=meta)
                                  for text, meta in zip(got["documents"], got["metadatas"])])
            chunks.sort(key=lambda c: (c.metadata["section_index"], c.metadata["chunk_index"]))
            metadata = {
                **top.metadata,  # title, collection, flags, score; chunk_id/section of the best match
                "confidential": any(c.metadata["confidential"] for c in chunks),
                "chunk_ids": [c.metadata["chunk_id"] for c in chunks],
                "parent": "document",
            }
            parents.append(Document(page_content=assemble_document(chunks), metadata=metadata))
        return parents

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        if self.parent == "document":
            return self._parent_documents(self._check(self._search(query, max(CANDIDATES, self.k))))
        docs = self._check(self._search(query, self.k)[: self.k])
        for doc in docs:
            doc.metadata["chunk_ids"] = [doc.metadata["chunk_id"]]
        return docs


def get_retriever(
    team_id: str, k: int = 5, include_superseded: bool = False, parent: str | None = None
) -> TeamRetriever:
    """Return the retriever for one team. Raises ValueError for an unknown team or parent mode.

    `parent` is "chunk" or "document"; None uses RETRIEVAL_PARENT from config.
    """
    if team_id not in TEAMS:
        raise ValueError(f"Unknown team '{team_id}'. Expected one of: {sorted(TEAMS)}")
    parent = parent or settings.retrieval_parent
    if parent not in PARENT_MODES:
        raise ValueError(f"Unknown parent mode '{parent}'. Expected one of: {sorted(PARENT_MODES)}")
    return TeamRetriever(team_id=team_id, k=k, include_superseded=include_superseded, parent=parent)


if __name__ == "__main__":
    # Same question to every team: only Sales should get the price list.
    question = "What is the monthly price of the ShelfSense Standard plan?"
    for team in sorted(TEAMS):
        print(f"\n=== {team}: {question}")
        for doc in get_retriever(team, k=3).invoke(question):
            m = doc.metadata
            print(f"  {m['score']:.3f}  [{m['collection']}] {m['document_title']} > {m['section']}"
                  f"  ({len(m['chunk_ids'])} chunks, {len(doc.page_content)} chars)")
