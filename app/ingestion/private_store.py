"""Documents of organizations on the public site, kept in PostgreSQL instead of Chroma.

Every organization has its own space, which starts empty and holds only what its people add. The rows are in
the database because the free host wipes its disk at every stop. For searching, app/retrieval/live_index.py
copies one team's part into a ChromaDB collection.

Everyone in a team reads its documents. Only the person who added one, or the team lead, may replace it,
delete it or change its date. The rule is checked here, in the same transaction as the change.

Only app/retrieval reads the text from here, so there is still one way to a team's documents.
"""

import re
from datetime import date, datetime, timezone

import numpy as np
from langchain_core.documents import Document
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core.audit import record
from app.core.auth import User
from app.core.database import LEAD, DocumentChunkRow, GapRow, InsightRow, OrganizationRow, TeamProfileRow, get_session

# Compare, Then and now and Conflicts read every document of a team at once, so the total is limited too.
MAX_DOCUMENTS = 20  # per team
MAX_TEAM_CHARS = 200_000


def age(day: date, old: bool) -> dict[str, str]:
    """How a chunk stores its document's age. Superseded documents are left out of normal answers."""
    return {"document_date": day.isoformat(), "doc_status": "superseded" if old else "current"}


class StorageFull(Exception):
    """The message is safe to show to the user."""


class NotYours(Exception):
    """Someone else added this document, and the user does not lead the team."""


def may_change(user: User, added_by: str | None) -> bool:
    return user.role == LEAD or (added_by is not None and added_by == user.user_id)


def owners(user: User) -> dict[str, str | None]:
    """Who added each document of the user's team."""
    with get_session() as session:
        return dict(session.execute(select(DocumentChunkRow.source, DocumentChunkRow.added_by)
                                    .where(*_of(user.space, user.team_id)).distinct()).all())


def _title(session: Session, user: User, source: str) -> str | None:
    """The title of a document the user may change, or None if their team has no such document."""
    row = session.scalar(select(DocumentChunkRow).where(*_of(user.space, user.team_id), DocumentChunkRow.source == source).limit(1))
    if row is not None and not may_change(user, row.added_by):
        raise NotYours("Only the person who added this document or the team lead can change it")
    return row and row.details["document_title"]


def _changed(session: Session, space: str) -> None:
    """Tell every search index that its copy is out of date. Part of the same transaction as the change."""
    session.execute(update(OrganizationRow).where(OrganizationRow.space == space)
                    .values(documents_version=OrganizationRow.documents_version + 1))


def documents_version(space: str) -> int | None:
    """Goes up with every change to the organization's documents. None if the organization is gone."""
    with get_session() as session:
        return session.scalar(select(OrganizationRow.documents_version).where(OrganizationRow.space == space))


def _of(space: str, team_id: str):
    return DocumentChunkRow.space == space, DocumentChunkRow.team_id == team_id


def _forget_analyses(session: Session, space: str, team_id: str) -> None:
    """Saved analyses quote the documents, so they go when a document is deleted or replaced."""
    session.execute(delete(InsightRow).where(InsightRow.team_id == team_id, InsightRow.content["space"].as_string() == space)
                    .execution_options(synchronize_session=False))


def _forget_quotes(session: Session, space: str, team_id: str, title: str) -> None:
    """Team profiles quote the documents too. The points stay, but the copied sentences go with their document."""
    for row in session.scalars(select(TeamProfileRow).where(TeamProfileRow.space == space, TeamProfileRow.team_id == team_id)):
        row.content = {section: [{**p, "document": "", "quote": ""} if p["document"].casefold() == title.casefold() else p for p in points]
                       for section, points in row.content.items()}


def _check_room(session: Session, user: User, source: str, chars: int) -> None:
    """The new document must fit next to the team's others. The version it replaces does not count."""
    mine = _of(user.space, user.team_id)
    others = session.scalar(select(func.count(DocumentChunkRow.source.distinct())).where(*mine, DocumentChunkRow.source != source))
    if others >= MAX_DOCUMENTS:
        raise StorageFull(f"A team can keep {MAX_DOCUMENTS} documents. Delete one first")
    used = session.scalar(select(func.sum(func.length(DocumentChunkRow.text))).where(*mine, DocumentChunkRow.source != source)) or 0
    if used + chars > MAX_TEAM_CHARS:
        raise StorageFull("Your team's documents are full. Delete one first")


def check_new(user: User, source: str, chars: int) -> None:
    """Would `save_document` accept this? Asked before anything is paid for."""
    with get_session() as session:
        _title(session, user, source)
        _check_room(session, user, source, chars)


def save_document(chunks: list[Document], vectors: list[list[float]], user: User) -> bool:
    """Store one document, replacing the version with the same name. Returns True if there was one."""
    sources = {chunk.metadata["source"] for chunk in chunks}
    if not user.is_visitor or len(sources) != 1 or any(c.metadata["collection"] != user.team_id for c in chunks):
        raise ValueError("Expected the chunks of one document for one team in a private space")
    source = sources.pop()
    with get_session() as session:
        session.get(OrganizationRow, user.space, with_for_update=True)  # one change at a time, so the limits hold
        old_title = _title(session, user, source)
        replaced = old_title is not None
        _check_room(session, user, source, sum(len(c.page_content) for c in chunks))
        if replaced:
            session.execute(delete(DocumentChunkRow).where(*_of(user.space, user.team_id), DocumentChunkRow.source == source))
            _forget_analyses(session, user.space, user.team_id)
            _forget_quotes(session, user.space, user.team_id, old_title)
        session.add_all(DocumentChunkRow(
            space=user.space, team_id=user.team_id, source=source, added_by=user.user_id, chunk_id=chunk.id,
            text=chunk.page_content, details=chunk.metadata, embedding=np.asarray(vector, dtype=np.float32).tobytes())
            for chunk, vector in zip(chunks, vectors, strict=True))
        record(session, user, f"{'replaced' if replaced else 'added'} the document {chunks[0].metadata['document_title']}", team=True)
        _changed(session, user.space)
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


def _reopen_gap(session: Session, user: User, source: str) -> None:
    """The note that answered a gap (uploads.prepare_note) is deleted, so the documents no longer answer it."""
    note = re.search(r"/Team note (\d{1,9}) - [^/]*$", source)
    if note:
        session.execute(update(GapRow).where(GapRow.id == int(note[1]), GapRow.space == user.space,
                                             GapRow.team_id == user.team_id, GapRow.status == "answered")
                        .values(status="open", assignee=None, updated_at=datetime.now(timezone.utc)))


def delete_document(user: User, source: str) -> bool:
    """Remove one document for good, with the analyses that quote it. False if this team has no such document."""
    with get_session() as session:
        title = _title(session, user, source)
        if title is None:
            return False
        session.execute(delete(DocumentChunkRow).where(*_of(user.space, user.team_id), DocumentChunkRow.source == source))
        _forget_analyses(session, user.space, user.team_id)
        _forget_quotes(session, user.space, user.team_id, title)
        _reopen_gap(session, user, source)
        record(session, user, f"deleted the document {title}", team=True)
        _changed(session, user.space)
        session.commit()
    return True


def set_document_age(user: User, source: str, day: date, old: bool) -> bool:
    """Change a document's date and whether a newer one replaced it. False if this team has no such document."""
    with get_session() as session:
        title = _title(session, user, source)
        if title is None:
            return False
        for row in session.scalars(select(DocumentChunkRow).where(*_of(user.space, user.team_id), DocumentChunkRow.source == source)):
            row.details = {**row.details, **age(day, old)}  # a new dict, because a change inside the old one is not noticed
        record(session, user, f"set the date of {title} to {day.isoformat()}{', an old version' if old else ''}", team=True)
        _changed(session, user.space)
        session.commit()
    return True
