"""The team's documents: list them, read one, and add a DOCX or PDF to the caller's own team only."""

from fastapi import APIRouter, HTTPException, UploadFile

from app.api.auth import CurrentUser
from app.ingestion.uploads import FILE_TYPES, InvalidDocument, UploadResult, index_upload
from app.retrieval.retriever import SHARED, refresh_keyword_index, team_documents

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@router.get("")
def list_documents(user: CurrentUser) -> list[dict]:
    """Every document this team may read, newest first."""
    return [{"source": d.source, "title": d.title, "date": d.date, "writer": d.writer, "superseded": d.superseded,
             "shared": d.collection == SHARED, "uploaded": d.source.startswith("uploads/")}
            for d in team_documents(user.team_id)]


@router.get("/text")
def read_document(source: str, user: CurrentUser) -> dict:
    """One document's text. A document of another team gives the same 404 as one that does not exist."""
    for d in team_documents(user.team_id):
        if d.source == source:
            return {"title": d.title, "date": d.date, "writer": d.writer, "superseded": d.superseded,
                    "sections": [{"heading": name, "text": body} for name, body in d.sections.items()]}
    raise HTTPException(404, "Document not found")


@router.post("/upload", response_model=UploadResult, status_code=201)
def upload(file: UploadFile, user: CurrentUser) -> UploadResult:
    """Add a DOCX or PDF to your own team's documents. Uploading the same file name again replaces it."""
    # The team is taken from the verified token; the endpoint has no team field at all.
    if user.is_visitor:
        raise HTTPException(403, "Uploads are off in the public demo")
    filename = file.filename or ""
    if not filename.lower().endswith(FILE_TYPES):
        raise HTTPException(415, "Only .docx and .pdf files are supported")
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        result = index_upload(filename, content, user)
    except InvalidDocument as error:
        raise HTTPException(422, str(error)) from error
    refresh_keyword_index()
    return result
