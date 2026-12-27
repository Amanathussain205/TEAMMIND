"""get_retriever(team_id): the single entry point to a team's Chroma collections.

A team searches its own collection plus `shared`, and nothing else. Superseded
documents are left out unless asked for. Every result carries its relevance score.

Accounts on the public site have a private `space`: their searches read only the documents they added
themselves (app/ingestion/private_store.py), with the same ranking. There the demo company's
collections cannot be opened at all.

Hybrid search (`hybrid=True`, the default from RETRIEVAL_HYBRID): two searches run on the
chunks and their rankings are merged with reciprocal rank fusion (RRF).
- Vector search finds chunks with the same *meaning* as the question.
- Keyword search (BM25) finds chunks with the same *words*: exact IDs such as SS-1207 or
  KI-304, names and dates, which meaning-based search tends to blur.
A chunk's `score` is always its vector relevance (0-1), also for chunks found only by
keywords, so the "I don't know" threshold in app/rag/chain.py keeps its meaning.

Reranking (`rerank=True`, the default from RETRIEVAL_RERANK): the RERANK_CANDIDATES best
chunks from the search above go to the LLM, which reads them together and orders them by how
well they answer the question (LangChain's LLMListwiseRerank, the compressor that
ContextualCompressionRetriever runs). The RERANK_TOP_N best are kept. Search ranks by
similarity; the reranker judges relevance to this exact question. If the call fails, the
search order is kept.

Parent-document retrieval (`parent="document"`, the default from RETRIEVAL_PARENT):
search still runs on the small chunks, which keeps it precise, but each result is the
whole document a matching chunk came from, rebuilt in order from all its chunks. The
`k` best documents are returned, ranked by their best chunk. With `parent="chunk"` the
`k` best chunks are returned as they are.
"""

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from langchain.chat_models import init_chat_model
from langchain_chroma import Chroma
from langchain_classic.retrievers.document_compressors import LLMListwiseRerank
from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, PrivateAttr
from rank_bm25 import BM25Okapi

from app.core.config import settings
from app.ingestion.indexer import COLLECTIONS, get_embeddings, get_vector_store
from app.ingestion.private_store import load_chunks

log = logging.getLogger(__name__)

TEAMS = {"dev", "sales", "social"}
SHARED = "shared"
MAIN = "main"  # the demo company; every other space belongs to one account
NOT_SUPERSEDED = {"doc_status": {"$ne": "superseded"}}
PARENT_MODES = {"chunk", "document"}
# Chunks taken from each search (per collection for vector search) before ranking and grouping.
CANDIDATES = 20
# Standard RRF constant: a chunk's fused score is the sum of 1 / (RRF_K + its rank) in each list.
RRF_K = 60
# Reranking: chunks the LLM orders, and how many of the best it keeps.
RERANK_CANDIDATES = 20
RERANK_TOP_N = 10
# Words, numbers, IDs with dashes or dots (SS-1207, v3.3) and hashtags (#DukaanDigital).
TOKEN_RE = re.compile(r"#?\w+(?:[-.]\w+)*")


def tokenize(text: str) -> list[str]:
    """Lowercased keyword tokens. Compound tokens are also split, so "SS-1207" matches "1207".

    "KI-304, #DukaanDigital" -> ["ki-304", "ki", "304", "#dukaandigital", "dukaandigital"]
    """
    tokens: list[str] = []
    for token in TOKEN_RE.findall(text.lower()):
        tokens.append(token)
        parts = [p for p in re.split(r"[-.#]", token) if p]
        if len(parts) > 1 or token.startswith("#"):
            tokens += parts
    return tokens


def reciprocal_rank_fusion(*rankings: list[Document]) -> list[Document]:
    """Merge rankings by reciprocal rank: chunks ranked high in either list, or fairly high in
    both, come first. Uses ranks only, so BM25 and cosine scores never have to be compared."""
    fused: dict[str, float] = defaultdict(float)
    first: dict[str, Document] = {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            fused[doc.id] += 1 / (RRF_K + rank)
            first.setdefault(doc.id, doc)
    order = sorted(fused, key=lambda chunk_id: fused[chunk_id], reverse=True)
    for chunk_id in order:
        first[chunk_id].metadata["rrf"] = round(fused[chunk_id], 5)
    return [first[chunk_id] for chunk_id in order]


def chunk_body(chunk: Document) -> str:
    """A chunk's text without its "Document: ... / Section: ..." header."""
    header = f"Document: {chunk.metadata['document_title']}\nSection: {chunk.metadata['section']}\n\n"
    return chunk.page_content.removeprefix(header)


def join_chunks(first: str, second: str) -> str:
    """Join two neighbouring chunks without repeating the text the splitter put in both."""
    for size in range(min(len(first), len(second), 400), 19, -1):
        if first.endswith(second[:size]):
            return first + second[size:]
    return f"{first}\n{second}" if first else second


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


@lru_cache
def _reranker() -> LLMListwiseRerank:
    """LLM reranker on the answering model (one extra call per question)."""
    effort = {"reasoning_effort": settings.llm_effort} if settings.llm_effort else {}
    llm = init_chat_model(settings.llm_model, model_provider="openai", api_key=settings.openai_api_key, **effort)
    return LLMListwiseRerank.from_llm(llm, top_n=RERANK_TOP_N)


def rerank(query: str, hits: list[Document]) -> list[Document]:
    """The RERANK_TOP_N most relevant of the first RERANK_CANDIDATES hits, most relevant first.

    Only chunks the team may see reach the LLM: the hits are already team-checked. A failed
    call (API or output format) keeps the search order, so a question is still answered.
    """
    candidates = hits[:RERANK_CANDIDATES]
    try:
        ranked = list(_reranker().compress_documents(candidates, query))
    except Exception as exc:  # the reranker improves order; it must not break answering
        log.warning("Reranking failed, keeping search order: %s", exc)
        return candidates[:RERANK_TOP_N]
    allowed = {id(c) for c in candidates}
    ranked = [d for d in ranked if id(d) in allowed]  # never more than what went in
    for position, doc in enumerate(ranked, start=1):
        doc.metadata["rerank"] = position
    return ranked


@lru_cache
def _keyword_index(team_id: str) -> tuple[BM25Okapi, list[Document]]:
    """BM25 index over the chunks one team may search (its collection + shared), built once
    from Chroma. Uploads refresh it (`refresh_keyword_index`); restart after running the indexer."""
    chunks: list[Document] = []
    for key in sorted({team_id, SHARED}):
        got = _store(COLLECTIONS[key]).get(include=["documents", "metadatas"])
        chunks += [Document(id=i, page_content=text, metadata=meta)
                   for i, text, meta in zip(got["ids"], got["documents"], got["metadatas"])]
    # BM25 cannot be built from nothing, so a team without any document gets one empty text.
    return BM25Okapi([tokenize(c.page_content) for c in chunks] or [[""]]), chunks


def _check_space(space: str) -> None:
    """On the public site the demo company does not exist; elsewhere, private spaces do not."""
    if (space == MAIN) == settings.demo_login:
        raise PermissionError(f"Space '{space}' does not exist while DEMO_LOGIN is {settings.demo_login}")


def _team_chunks(team_id: str, space: str) -> list[Document]:
    """Every chunk one team may read, checked again after loading."""
    _check_space(space)
    chunks = _keyword_index(team_id)[1] if space == MAIN else load_chunks(space, team_id)[0]
    for chunk in chunks:
        _check_chunk(chunk, team_id, space)
    return chunks


def _check_chunk(chunk: Document, team_id: str, space: str) -> None:
    """Second line of defence: a chunk of another team or another account must never come back."""
    found = chunk.metadata.get("collection")
    if found not in readable(team_id, space) or chunk.metadata.get("space", MAIN) != space:
        raise PermissionError(f"Team '{team_id}' received a chunk from '{found}'")


def readable(team_id: str, space: str) -> set[str]:
    """The collections one team may read. A private space has no company-wide documents."""
    return {team_id, SHARED} if space == MAIN else {team_id}


def refresh_keyword_index() -> None:
    """Forget the cached BM25 indexes, so the next search also finds newly uploaded chunks."""
    _keyword_index.cache_clear()


def warm_up() -> None:
    """Load everything the first question needs, so the first visitor does not wait for it."""
    if not settings.demo_login:
        for team in sorted(TEAMS):
            _keyword_index(team)
    _reranker()
    _embeddings().embed_query("warm up")  # opens the connection; costs next to nothing


@dataclass(frozen=True)
class TeamDocument:
    """One whole document a team may read, with its text per section."""

    source: str
    title: str
    collection: str
    date: str
    writer: str
    superseded: bool
    confidential: bool  # at least one passage is confidential
    sections: dict[str, str] = field(hash=False)

    @property
    def text(self) -> str:
        return "\n".join(f"\nSection: {name}\n{body}" for name, body in self.sections.items()).strip()


def team_documents(team_id: str, include_confidential: bool = True, space: str = MAIN) -> list[TeamDocument]:
    """Every document one team may read (its own collection plus shared), newest first.

    Used where a whole document set is needed instead of a search: the document list, the
    comparison table, the timeline and the conflict check. Same team check as a search.
    """
    if team_id not in TEAMS:
        raise ValueError(f"Unknown team '{team_id}'. Expected one of: {sorted(TEAMS)}")
    groups: dict[str, list[Document]] = defaultdict(list)
    for chunk in _team_chunks(team_id, space):
        groups[chunk.metadata["source"]].append(chunk)
    documents = []
    for source, chunks in groups.items():
        chunks = sorted(chunks, key=lambda c: (c.metadata["section_index"], c.metadata["chunk_index"]))
        sections: dict[str, str] = {}
        for chunk in chunks:
            if chunk.metadata["confidential"] and not include_confidential:
                continue
            name = chunk.metadata["section"]
            sections[name] = join_chunks(sections.get(name, ""), chunk_body(chunk))
        if sections:
            m = chunks[0].metadata
            documents.append(TeamDocument(
                source=source, title=m["document_title"], collection=m["collection"], date=m["document_date"],
                writer=m["writer"], superseded=m.get("doc_status") == "superseded",
                confidential=any(c.metadata["confidential"] for c in chunks), sections=sections))
    return sorted(documents, key=lambda d: (d.date, d.title), reverse=True)


class TeamRetriever(BaseRetriever):
    """Searches one team's collection plus `shared` (vector, or vector + keywords)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    team_id: str
    space: str = MAIN
    k: int = 5
    include_superseded: bool = False
    parent: str = "chunk"
    hybrid: bool = False
    rerank: bool = False
    # Confidential passages are removed before ranking and from whole documents. Used for text that
    # another team may receive (app/rag/requests.py).
    exclude_confidential: bool = False
    # Filled by each search, for "How it searched": passages found, kept, and documents read.
    stats: dict = {}
    # A private space's chunks and vectors, read fresh for each search.
    _private: tuple[list[Document], np.ndarray] = PrivateAttr(default=([], np.empty((0, 0))))

    @property
    def allowed_collections(self) -> set[str]:
        return readable(self.team_id, self.space)

    def _vector_hits(self, embedding: list[float], n: int) -> list[Document]:
        """The n best chunks by meaning per allowed collection, merged, best first."""
        if self.space != MAIN:
            return self._private_vector_hits(embedding, n)
        where = None if self.include_superseded else NOT_SUPERSEDED
        hits: list[Document] = []
        for key in sorted(self.allowed_collections):
            # This call returns cosine distance; relevance = 1 - distance (0 unrelated, 1 identical).
            for doc, distance in _store(COLLECTIONS[key]).similarity_search_by_vector_with_relevance_scores(
                embedding, k=n, filter=where
            ):
                doc.metadata["score"] = round(1 - distance, 4)
                hits.append(doc)
        hits.sort(key=lambda d: d.metadata["score"], reverse=True)
        return hits

    def _private_vector_hits(self, embedding: list[float], n: int) -> list[Document]:
        """The same for a private space: the question's vector against every chunk's vector."""
        chunks, vectors = self._private
        query = np.asarray(embedding)
        scores = vectors @ query / (np.linalg.norm(vectors, axis=1) * np.linalg.norm(query))
        hits = []
        for i in np.argsort(-scores, kind="stable"):
            chunk = chunks[i]
            if not self.include_superseded and chunk.metadata.get("doc_status") == "superseded":
                continue
            hits.append(Document(id=chunk.id, page_content=chunk.page_content,
                                 metadata={**chunk.metadata, "score": round(float(scores[i]), 4)}))
            if len(hits) == n:
                break
        return hits

    def _keyword_hits(self, query: str, n: int) -> list[Document]:
        """The n best chunks by BM25 keyword score, best first; chunks sharing no word are left out."""
        if self.space == MAIN:
            index, chunks = _keyword_index(self.team_id)
        else:
            chunks = self._private[0]
            index = BM25Okapi([tokenize(c.page_content) for c in chunks])
        scores = index.get_scores(tokenize(query))
        hits: list[Document] = []
        for i in sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True):
            if scores[i] <= 0 or len(hits) == n:
                break
            chunk = chunks[i]
            if not self.include_superseded and chunk.metadata.get("doc_status") == "superseded":
                continue
            # A copy, so scores added later never change the cached index.
            hits.append(Document(id=chunk.id, page_content=chunk.page_content, metadata=dict(chunk.metadata)))
        return hits

    def _add_vector_scores(self, docs: list[Document], embedding: list[float]) -> None:
        """Give chunks found only by keywords their vector relevance too (cosine similarity)."""
        missing: dict[str, list[Document]] = defaultdict(list)
        for doc in docs:
            if "score" not in doc.metadata:
                missing[doc.metadata["collection"]].append(doc)
        query = np.asarray(embedding)
        for collection, group in missing.items():
            if self.space == MAIN:
                got = _store(COLLECTIONS[collection]).get(ids=[d.id for d in group], include=["embeddings"])
                vectors = dict(zip(got["ids"], got["embeddings"]))
            else:
                vectors = {chunk.id: vector for chunk, vector in zip(*self._private)}
            for doc in group:
                v = np.asarray(vectors[doc.id])
                doc.metadata["score"] = round(float(v @ query / (np.linalg.norm(v) * np.linalg.norm(query))), 4)

    def _search(self, query: str, n: int) -> list[Document]:
        """Ranked chunk candidates, best first, each with its vector relevance `score`."""
        embedding = _embeddings().embed_query(query)
        vector = self._vector_hits(embedding, n)
        if not self.hybrid:
            return vector
        fused = reciprocal_rank_fusion(vector, self._keyword_hits(query, n))
        self._add_vector_scores(fused, embedding)
        return fused

    def _check(self, docs: list[Document]) -> list[Document]:
        for doc in docs:
            _check_chunk(doc, self.team_id, self.space)
        return docs

    def _parent_documents(self, hits: list[Document]) -> list[Document]:
        """Group chunk hits by source file and return the k best files, each rebuilt whole.

        Files are ranked by their best-ranked chunk; a file's score is the highest vector
        relevance among its hits."""
        best: dict[str, Document] = {}
        top_score: dict[str, float] = defaultdict(float)
        for hit in hits:  # best first, so the first hit per file is its best-ranked chunk
            source = hit.metadata["source"]
            best.setdefault(source, hit)
            top_score[source] = max(top_score[source], hit.metadata["score"])
        parents = []
        for source, top in list(best.items())[: self.k]:
            if self.space == MAIN:
                store = _store(COLLECTIONS[top.metadata["collection"]])
                got = store.get(where={"source": source}, include=["documents", "metadatas"])
                chunks = [Document(page_content=text, metadata=meta)
                          for text, meta in zip(got["documents"], got["metadatas"])]
            else:
                chunks = [c for c in self._private[0] if c.metadata["source"] == source]
            chunks = self._check(chunks)
            if self.exclude_confidential:
                chunks = [c for c in chunks if not c.metadata["confidential"]]
            chunks.sort(key=lambda c: (c.metadata["section_index"], c.metadata["chunk_index"]))
            metadata = {
                **top.metadata,  # title, collection, flags; chunk_id/section of the best match
                "score": top_score[source],
                "confidential": any(c.metadata["confidential"] for c in chunks),
                "chunk_ids": [c.metadata["chunk_id"] for c in chunks],
                "parent": "document",
            }
            parents.append(Document(page_content=assemble_document(chunks), metadata=metadata))
        return parents

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        _check_space(self.space)
        if self.space != MAIN:
            self._private = load_chunks(self.space, self.team_id)
            if not self._private[0]:  # nothing to search, so no paid call either
                self.stats = {"found": 0, "kept": 0}
                return []
        hits = self._check(self._search(query, max(CANDIDATES, self.k)))
        if self.exclude_confidential:
            hits = [h for h in hits if not h.metadata["confidential"]]
        found = len(hits)
        if self.rerank:
            hits = rerank(query, hits)
        self.stats = {"found": found, "kept": len(hits)}
        if self.parent == "document":
            return self._parent_documents(hits)
        docs = hits[: self.k]
        for doc in docs:
            doc.metadata["chunk_ids"] = [doc.metadata["chunk_id"]]
        return docs


def get_retriever(
    team_id: str,
    k: int = 5,
    include_superseded: bool = False,
    parent: str | None = None,
    hybrid: bool | None = None,
    rerank: bool | None = None,
    exclude_confidential: bool = False,
    space: str = MAIN,
) -> TeamRetriever:
    """Return the retriever for one team. Raises ValueError for an unknown team or parent mode.

    `space` must come from the logged-in user, like the team. Leaving it out on the public site fails.

    `parent` is "chunk" or "document"; None uses RETRIEVAL_PARENT from config.
    `hybrid` adds BM25 keyword search to vector search; None uses RETRIEVAL_HYBRID from config.
    `rerank` lets the LLM reorder the best chunks; None uses RETRIEVAL_RERANK from config.
    """
    if team_id not in TEAMS:
        raise ValueError(f"Unknown team '{team_id}'. Expected one of: {sorted(TEAMS)}")
    parent = parent or settings.retrieval_parent
    if parent not in PARENT_MODES:
        raise ValueError(f"Unknown parent mode '{parent}'. Expected one of: {sorted(PARENT_MODES)}")
    hybrid = settings.retrieval_hybrid if hybrid is None else hybrid
    rerank = settings.retrieval_rerank if rerank is None else rerank
    return TeamRetriever(team_id=team_id, space=space, k=k, include_superseded=include_superseded,
                         parent=parent, hybrid=hybrid, rerank=rerank,
                         exclude_confidential=exclude_confidential)


if __name__ == "__main__":
    # Same question to every team: only Sales should get the price list.
    question = "What is the monthly price of the ShelfSense Standard plan?"
    for team in sorted(TEAMS):
        print(f"\n=== {team}: {question}")
        for doc in get_retriever(team, k=3).invoke(question):
            m = doc.metadata
            print(f"  {m['score']:.3f}  [{m['collection']}] {m['document_title']} > {m['section']}"
                  f"  ({len(m['chunk_ids'])} chunks, {len(doc.page_content)} chars)")
