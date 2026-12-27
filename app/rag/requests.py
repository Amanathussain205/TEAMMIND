"""Through the glass: one team asks another, and a person there approves the exact reply.

The asking team never searches the other team's documents. A draft is made with the answering
team's own search, without any confidential passage, and only the answering team sees it.
Before a reply leaves, code checks that it holds no secret code and no confidential wording.
"""

from app.profiles.builder import SECRET_CODE, normalize
from app.rag.chain import NO_ANSWER, SCORE_THRESHOLD, TOP_DOCS, cited_numbers, generate, to_sources
from app.rag.passages import CITATION
from app.retrieval.retriever import MAIN, get_retriever, team_documents

COPIED_WORDS = 7  # this many words in a row from a confidential passage count as copied


class NotAllowedToShare(Exception):
    """The message is safe to show to the answering team."""


def draft_reply(question: str, to_team: str, space: str = MAIN) -> dict | None:
    """A reply drafted from the answering team's open documents, or None if they hold no answer."""
    docs = get_retriever(to_team, k=TOP_DOCS, parent="document", exclude_confidential=True, space=space).invoke(question)
    if any(d.metadata["confidential"] for d in docs):
        raise PermissionError(f"A confidential passage reached a draft of team '{to_team}'")
    if not docs or max(d.metadata["score"] for d in docs) < SCORE_THRESHOLD:
        return None
    answer = generate(question, to_team, docs)
    if NO_ANSWER.lower() in answer.lower():
        return None
    text = CITATION.sub("", answer).strip()
    try:
        check_reply(text, to_team, space)
    except NotAllowedToShare:
        return None
    sources = to_sources(docs, cited_numbers(answer), answer)
    return {"text": text, "sources": [s.model_dump() for s in sources if s.cited]}


def confidential_texts(team_id: str, space: str = MAIN) -> list[str]:
    """The confidential passages of one team: what the full documents hold and the open ones do not."""
    open_text = {d.source: normalize(d.text) for d in team_documents(team_id, include_confidential=False, space=space)}
    texts = []
    for document in team_documents(team_id, space=space):
        if document.confidential:
            known = open_text.get(document.source, "")
            texts += [line for line in map(normalize, document.text.split("\n")) if line and line not in known]
    return texts


def check_reply(reply: str, team_id: str, space: str = MAIN) -> None:
    """Refuse a reply that repeats a secret code or a run of words from a confidential passage."""
    if SECRET_CODE.search(reply):
        raise NotAllowedToShare("This reply contains a confidential code. Remove it before you send.")
    words = normalize(reply).split()
    runs = {" ".join(words[i:i + COPIED_WORDS]) for i in range(len(words) - COPIED_WORDS + 1)}
    if any(run in text for text in confidential_texts(team_id, space) for run in runs):
        raise NotAllowedToShare("This reply repeats a confidential passage of your team. Reword it before you send.")
