"""The team's documents: list them, read one, and add a DOCX, PDF or Markdown file to the caller's own team only."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from pydantic import AfterValidator, BaseModel, ConfigDict

from app.api.auth import CurrentUser, address_of
from app.core.config import reference_date
from app.core.limits import spend
from app.ingestion import private_store
from app.ingestion.uploads import FILE_TYPES, InvalidDocument, UploadResult, prepare_upload, store_upload
from app.retrieval.retriever import SHARED, refresh_keyword_index, team_documents

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ONLINE_BYTES = 4 * 1024 * 1024  # Vercel refuses a request above 4.5 MB before it reaches us


def _not_in_the_future(day: date) -> date:
    # One day more, because it can already be tomorrow where the visitor lives.
    if day > reference_date() + timedelta(days=1):
        raise ValueError("The date is in the future")
    return day


DocumentDate = Annotated[date, AfterValidator(_not_in_the_future)]


class Age(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    date: DocumentDate
    old: bool


@contextmanager
def _own_documents() -> Iterator[None]:
    try:
        yield
    except private_store.NotYours as error:
        raise HTTPException(403, str(error)) from error


@router.get("")
def list_documents(user: CurrentUser) -> list[dict]:
    """Every document this team may read, newest first, and whether this person may change it."""
    added_by = private_store.owners(user) if user.is_visitor else {}
    return [{"source": d.source, "title": d.title, "date": d.date, "writer": d.writer, "superseded": d.superseded,
             "shared": d.collection == SHARED, "uploaded": d.source.startswith("uploads/"),
             "mine": d.source in added_by and private_store.may_change(user, added_by[d.source])}
            for d in team_documents(user.team_id, space=user.space)]


@router.get("/text")
def read_document(source: str, user: CurrentUser) -> dict:
    """One document's text. A document of another team gives the same 404 as one that does not exist."""
    for d in team_documents(user.team_id, space=user.space):
        if d.source == source:
            return {"title": d.title, "date": d.date, "writer": d.writer, "superseded": d.superseded,
                    "sections": [{"heading": name, "text": body} for name, body in d.sections.items()]}
    raise HTTPException(404, "Document not found")


@router.post("/upload", response_model=UploadResult, status_code=201)
def upload(file: UploadFile, user: CurrentUser, request: Request, document_date: Annotated[DocumentDate | None, Form()] = None,
           old: Annotated[bool, Form()] = False) -> UploadResult:
    """Add a DOCX, PDF or Markdown file to your own team's documents. Uploading the same file name again replaces it.

    `document_date` is the document's own date (today if missing), `old` marks a version that a newer one replaced.
    """
    # The team is taken from the verified token; the endpoint has no team field at all.
    filename = file.filename or ""
    if not filename.lower().endswith(FILE_TYPES):
        raise HTTPException(415, "Only Word (.docx), PDF and Markdown (.md) files are supported")
    most = MAX_ONLINE_BYTES if user.is_visitor else MAX_UPLOAD_BYTES
    content = file.file.read(most + 1)
    if len(content) > most:
        raise HTTPException(413, f"The file is larger than {most // (1024 * 1024)} MB")
    try:
        ready = prepare_upload(filename, content, user, document_date, old)
        spend(user, address_of(request))  # after the checks, so a refused file costs nothing
        result = store_upload(ready, user)
    except InvalidDocument as error:
        raise HTTPException(422, str(error)) from error
    except private_store.NotYours as error:
        raise HTTPException(403, "Someone else added a document with this name. Rename your file, or ask them or your team lead") from error
    refresh_keyword_index()
    return result


@router.patch("", status_code=204)
def change_age(body: Age, user: CurrentUser) -> None:
    """Correct a document's date, or mark it as an old version. Only in a private space."""
    with _own_documents():
        if not user.is_visitor or not private_store.set_document_age(user, body.source, body.date, body.old):
            raise HTTPException(404, "Document not found")


@router.delete("", status_code=204)
def delete(source: str, user: CurrentUser) -> None:
    """Delete a document you added; the team lead can delete every document of the team. Only in a private space."""
    with _own_documents():
        if not user.is_visitor or not private_store.delete_document(user, source):
            raise HTTPException(404, "Document not found")
