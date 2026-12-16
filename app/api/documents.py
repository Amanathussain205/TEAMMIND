"""POST /documents/upload -> index a DOCX into the caller's team collection only."""

from fastapi import APIRouter, HTTPException, UploadFile

from app.api.auth import CurrentUser
from app.ingestion.uploads import InvalidDocument, UploadResult, index_upload
from app.retrieval.retriever import refresh_keyword_index

router = APIRouter(prefix="/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


@router.post("/upload", response_model=UploadResult, status_code=201)
def upload(file: UploadFile, user: CurrentUser) -> UploadResult:
    """Add a DOCX to your own team's documents. Uploading the same file name again replaces it."""
    # The team is taken from the verified token; the endpoint has no team field at all.
    filename = file.filename or ""
    if not filename.lower().endswith(".docx"):
        raise HTTPException(415, "Only .docx files are supported")
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        result = index_upload(filename, content, user)
    except InvalidDocument as error:
        raise HTTPException(422, str(error)) from error
    refresh_keyword_index()
    return result
