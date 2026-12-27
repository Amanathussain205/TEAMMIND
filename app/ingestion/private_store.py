"""Documents of accounts on the public site, kept in PostgreSQL instead of Chroma.

Every account has its own space, which starts empty and holds only what its owner adds. The rows are in
the database because the free host wipes its disk at every stop. One space is small (see the limits
below), so all its vectors are compared directly; no vector database is needed for that.

Only app/retrieval/retriever.py reads from here, so there is still one way to a team's documents.
"""

from datetime import date

import numpy as np
from langchain_core.documents import Document
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.database import DocumentChunkRow, InsightRow, get_session

# Compare, Then and now and Conflicts read every document of a team at once, so the total is limited too.
MAX_DOCUMENTS = 20  # per account, over all its teams
MAX_TEAM_CHARS = 200_000


def age(day: date, old: bool) -> dict[str, str]:
    """How a chunk stores its document's age. Superseded documents are left out of normal answers."""
    return {"document_date": day.isoformat(), "doc_status": "superseded" if old else "current"}


class StorageFull(Exception):
    """The message is safe to show to the user."""


def _of(space: str, team_id: str):
    return DocumentChunkRow.space == space, DocumentChunkRow.team_id == team_id


def _forget_analyses(session: Session, space: str, team_id: str) -> None:
    """Saved analyses quote the documents, so they go when a document is deleted or replaced."""
    session.execute(delete(InsightRow).where(InsightRow.team_id == team_id, InsightRow.content["space"].as_string() == space)
                    .execution_options(synchronize_session=False))


def save_document(chunks: list[Document], vectors: list[list[float]], space: str, team_id: str) -> bool:
    """Store one document, replacing the version with the same name. Returns True if there was one."""
    sources = {chunk.metadata["source"] for chunk in chunks}
    if space == "main" or len(sources) != 1 or any(c.metadata["collection"] != team_id for c in chunks):
        raise ValueError("Expected the chunks of one document for one team in a private space")
    source = sources.pop()
    with get_session() as session:
        stored = session.execute(select(DocumentChunkRow.team_id, DocumentChunkRow.source)
                                 .where(DocumentChunkRow.space == space).distinct())
        others = {tuple(row) for row in stored} - {(team_id, source)}
        if len(others) >= MAX_DOCUMENTS:
            raise StorageFull(f"You can keep {MAX_DOCUMENTS} documents. Delete one first")
        used = session.scalar(select(func.sum(func.length(DocumentChunkRow.text)))
                              .where(*_of(space, team_id), DocumentChunkRow.source != source)) or 0
        if used + sum(len(c.page_content) for c in chunks) > MAX_TEAM_CHARS:
            raise StorageFull("This team's documents are full. Delete one first")
        replaced = session.execute(delete(DocumentChunkRow).where(
            *_of(space, team_id), DocumentChunkRow.source == source)).rowcount > 0
        if replaced:
            _forget_analyses(session, space, team_id)
        session.add_all(DocumentChunkRow(
            space=space, team_id=team_id, source=source, chunk_id=chunk.id, text=chunk.page_content,
            details=chunk.metadata, embedding=np.asarray(vector, dtype=np.float32).tobytes())
            for chunk, vector in zip(chunks, vectors, strict=True))
        session.commit()  # old and new version change together, or not at all
    return replaced


def load_chunks(space: str, team_id: str) -> tuple[list[Document], np.ndarray]:
    """Every chunk of one team in one space, with its vector in the same row of the matrix."""
    with get_session() as session:
        rows = session.scalars(select(DocumentChunkRow).where(*_of(space, team_id)).order_by(DocumentChunkRow.id)).all()
        # The space comes from the row itself, so the retriever can check it a second time.
        chunks = [Document(id=r.chunk_id, page_content=r.text, metadata={**r.details, "space": r.space}) for r in rows]
        vectors = [np.frombuffer(r.embedding, dtype=np.float32) for r in rows]
    return chunks, np.stack(vectors) if vectors else np.empty((0, 0), dtype=np.float32)


def delete_document(space: str, team_id: str, source: str) -> bool:
    """Remove one document for good, with the analyses that quote it. False if this team has no such document."""
    with get_session() as session:
        found = session.execute(delete(DocumentChunkRow).where(
            *_of(space, team_id), DocumentChunkRow.source == source)).rowcount > 0
        if found:
            _forget_analyses(session, space, team_id)
        session.commit()
    return found


def set_document_age(space: str, team_id: str, source: str, day: date, old: bool) -> bool:
    """Change a document's date and whether a newer one replaced it. False if this team has no such document."""
    with get_session() as session:
        rows = session.scalars(select(DocumentChunkRow).where(*_of(space, team_id), DocumentChunkRow.source == source)).all()
        for row in rows:  # a new dict, because a change inside the old one is not noticed
            row.details = {**row.details, **age(day, old)}
        session.commit()
    return bool(rows)
