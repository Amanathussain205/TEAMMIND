"""Turn one uploaded DOCX into chunks in the uploader's team collection.

The same loader and splitter as the corpus are used, so uploaded and corpus documents
are searched in exactly the same way.
"""

import re
import zipfile
from datetime import date
from io import BytesIO
from pathlib import Path

from pydantic import BaseModel

from app.core.auth import User
from app.ingestion.indexer import COLLECTIONS, replace_document
from app.ingestion.loaders import BOOL_FIELDS, REPO_ROOT, load_docx
from app.ingestion.splitter import split_documents

UPLOAD_DIR = REPO_ROOT / "storage" / "uploads"
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024
# Answers use whole documents (the 3 best), so one huge file would make every question slow and
# expensive. About 10,000 tokens; the largest corpus document is about 6,500 characters.
MAX_TEXT_CHARS = 40_000
INTRO_HEADING = "Introduction"


class InvalidDocument(Exception):
    """The file cannot be indexed; the message is safe to show to the user."""


class UploadResult(BaseModel):
    document_title: str
    source: str
    team_id: str
    chunks: int
    confidential_chunks: int
    replaced: bool  # True if a file with the same name was already uploaded by this team


def safe_filename(filename: str) -> str:
    """Only the file's own name, without folders or unusual characters ("..\\\\a/b?.docx" -> "b_.docx")."""
    name = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"[^\w .()-]", "_", Path(name).stem).strip(" .")[:100]
    if not stem:
        raise InvalidDocument("The file needs a name")
    return f"{stem}.docx"


def _check_archive(content: bytes) -> None:
    """A DOCX is a ZIP file: refuse broken ones and "zip bombs" that unpack to a huge size."""
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            size = sum(item.file_size for item in archive.infolist())
    except zipfile.BadZipFile as error:
        raise InvalidDocument("The file is not a valid DOCX document") from error
    if size > MAX_UNZIPPED_BYTES:
        raise InvalidDocument("The document is too large once unpacked")


def index_upload(filename: str, content: bytes, user: User) -> UploadResult:
    """Load, split, embed and store one file for the user's team. The user must come from the JWT."""
    name = safe_filename(filename)
    _check_archive(content)
    title = " ".join(Path(name).stem.replace("_", " ").split()) or name
    row = {
        "source_file": f"uploads/{user.team_id}/{name}",
        "collection": user.team_id,
        "chroma_collection": COLLECTIONS[user.team_id],
        "access": user.team_id,
        "document_title": title,
        "document_date": date.today().isoformat(),
        "writer": user.name,
        "classification": "UPLOADED",
        "doc_status": "current",
        **dict.fromkeys(BOOL_FIELDS, False),
    }
    try:
        sections = list(load_docx(BytesIO(content), row, intro_heading=INTRO_HEADING))
    except Exception as error:  # python-docx raises many different errors on damaged files
        raise InvalidDocument("The document could not be read, or it contains no text") from error
    if sum(len(section.page_content) for section in sections) > MAX_TEXT_CHARS:
        raise InvalidDocument(f"The document has more than {MAX_TEXT_CHARS:,} characters; split it into smaller files")

    chunks = split_documents(sections)
    replaced = replace_document(chunks, user.team_id)

    # Keep the original: the index can be rebuilt, the user's file cannot.
    folder = UPLOAD_DIR / user.team_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(content)

    return UploadResult(
        document_title=title,
        source=row["source_file"],
        team_id=user.team_id,
        chunks=len(chunks),
        confidential_chunks=sum(chunk.metadata["confidential"] for chunk in chunks),
        replaced=replaced,
    )
