"""Hybrid search: BM25 keywords + vector meaning, merged by reciprocal rank fusion."""

from langchain_core.documents import Document

from app.rag.chain import SCORE_THRESHOLD
from app.retrieval.retriever import (
    RRF_K,
    _keyword_index,
    _store,
    get_retriever,
    reciprocal_rank_fusion,
    tokenize,
)


def _doc(chunk_id: str) -> Document:
    return Document(id=chunk_id, page_content=chunk_id, metadata={})


def test_tokenize_keeps_ids_and_hashtags_whole_and_split():
    assert tokenize("Why was SS-1207 P2? #DukaanSmart v3.3") == [
        "why", "was", "ss-1207", "ss", "1207", "p2", "#dukaansmart", "dukaansmart", "v3.3", "v3", "3"]


def test_rrf_rewards_chunks_found_by_both_searches():
    vector = [_doc("a"), _doc("b"), _doc("c")]
    keyword = [_doc("c"), _doc("d")]
    fused = reciprocal_rank_fusion(vector, keyword)
    # c (rank 3 + rank 1) beats a (rank 1 only); b and d are both rank 2 once, a tie kept in first-seen order.
    assert [d.id for d in fused] == ["c", "a", "b", "d"]
    assert fused[0].metadata["rrf"] == round(1 / (RRF_K + 3) + 1 / (RRF_K + 1), 5)


def test_keyword_index_holds_only_the_teams_own_and_shared_chunks():
    for team in ("dev", "sales", "social"):
        _, chunks = _keyword_index(team)
        assert {c.metadata["collection"] for c in chunks} == {team, "shared"}


def test_exact_ticket_id_is_found_by_keywords():
    """TM-041: meaning-only search misses the stand-up log that explains SS-1207."""
    question = "Why was SS-1207 classified as P2 rather than P1?"
    hybrid = get_retriever("dev", k=3, parent="document", hybrid=True).invoke(question)
    assert "Stand-up Log" in hybrid[0].metadata["document_title"]


def test_keyword_only_hits_get_the_same_vector_score_chroma_gives():
    docs = get_retriever("dev", k=40, parent="chunk", hybrid=True).invoke("SS-1207 P2")
    target = docs[0]
    distance = _store("team_dev").similarity_search_by_vector_with_relevance_scores(
        _store("team_dev")._embedding_function.embed_query("SS-1207 P2"), k=200)
    chroma = {d.id: round(1 - dist, 4) for d, dist in distance}
    assert abs(chroma[target.id] - target.metadata["score"]) < 1e-3


def test_superseded_chunks_stay_out_of_keyword_results():
    docs = get_retriever("sales", k=20, parent="chunk", hybrid=True).invoke("ShelfSense Price List 2025 SUPERSEDED")
    assert all(d.metadata["doc_status"] != "superseded" for d in docs)


def test_off_topic_question_still_falls_below_the_threshold():
    docs = get_retriever("sales", k=3, hybrid=True).invoke("What is the weather in Lahore?")
    assert max(d.metadata["score"] for d in docs) < SCORE_THRESHOLD
