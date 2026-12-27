"""Turn one uploaded DOCX or PDF into chunks in the uploader's team collection.

The same loader and splitter as the corpus are used, so uploaded and corpus documents
are searched in exactly the same way.
"""

import re
import zipfile
from collections.abc import Iterator
from datetime import date
from io import BytesIO
from pathlib import Path

import docx
from langchain_core.documents import Document
from pydantic import BaseModel
from pypdf import PdfReader

from app.core.auth import User
from app.core.config import reference_date
from app.ingestion import private_store
from app.ingestion.indexer import COLLECTIONS, get_embeddings, replace_document
from app.ingestion.loaders import BOOL_FIELDS, REPO_ROOT, make_section, load_docx
from app.ingestion.splitter import split_documents

UPLOAD_DIR = REPO_ROOT / "storage" / "uploads"
MAX_UNZIPPED_BYTES = 100 * 1024 * 1024
# Answers use whole documents (the 3 best), so one huge file would make every question slow and
# expensive. About 10,000 tokens; the largest corpus document is about 6,500 characters.
MAX_TEXT_CHARS = 40_000
INTRO_HEADING = "Introduction"
MAX_PDF_PAGES = 60
FILE_TYPES = (".docx", ".pdf")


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
    suffix = Path(name).suffix.lower()
    if suffix not in FILE_TYPES:
        raise InvalidDocument("Only .docx and .pdf files are supported")
    stem = re.sub(r"[^\w .()-]", "_", Path(name).stem).strip(" .")[:100]
    if not stem:
        raise InvalidDocument("The file needs a name")
    return f"{stem}{suffix}"


def _check_archive(content: bytes) -> None:
    """A DOCX is a ZIP file: refuse broken ones and "zip bombs" that unpack to a huge size."""
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            size = sum(item.file_size for item in archive.infolist())
    except zipfile.BadZipFile as error:
        raise InvalidDocument("The file is not a valid DOCX document") from error
    if size > MAX_UNZIPPED_BYTES:
        raise InvalidDocument("The document is too large once unpacked")


def load_pdf(content: bytes, row: dict) -> Iterator[Document]:
    """One section per page. A page with a line that starts with CONFIDENTIAL is confidential as a whole,
    because a PDF does not say where a paragraph ends."""
    try:
        reader = PdfReader(BytesIO(content))
        if reader.is_encrypted:
            raise InvalidDocument("The PDF is locked with a password")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise InvalidDocument(f"The PDF has more than {MAX_PDF_PAGES} pages; split it into smaller files")
        pages = [page.extract_text() or "" for page in reader.pages]
    except InvalidDocument:
        raise
    except Exception as error:  # pypdf raises many different errors on damaged files
        raise InvalidDocument("The file is not a valid PDF document") from error
    if not any(text.strip() for text in pages):
        raise InvalidDocument("The PDF contains no text. Scanned pages are pictures and cannot be read yet")
    for number, text in enumerate(pages, start=1):
        lines = [" ".join(line.split()) for line in text.replace("\x00", "").splitlines()]
        lines = [line for line in lines if line]
        if lines:
            confidential = any(line.upper().startswith("CONFIDENTIAL") for line in lines)
            yield make_section([("para", "\n".join(lines))], f"Page {number}", row, confidential)


def _load(name: str, content: bytes, row: dict) -> list[Document]:
    if name.endswith(".pdf"):
        return list(load_pdf(content, row))
    _check_archive(content)
    try:
        return list(load_docx(BytesIO(content), row, intro_heading=INTRO_HEADING))
    except Exception as error:  # python-docx raises many different errors on damaged files
        raise InvalidDocument("The document could not be read, or it contains no text") from error


def index_note(number: int, question: str, text: str, user: User) -> UploadResult:
    """Save what someone wrote about an open question as a small document of their team."""
    document = docx.Document()
    document.add_paragraph(question, style="Heading 2")
    for line in filter(None, map(str.strip, text.splitlines())):
        document.add_paragraph(line)
    buffer = BytesIO()
    document.save(buffer)
    topic = " ".join(re.findall(r"[\w'-]+", question))[:70].strip()
    return index_upload(f"Team note {number} - {topic}.docx", buffer.getvalue(), user)


def index_upload(filename: str, content: bytes, user: User, day: date | None = None, old: bool = False) -> UploadResult:
    """Load, split, embed and store one file for the user's team. The user must come from the JWT.

    An account on the public site stores it in its private space, everyone else in the team's collection.
    `day` is the document's own date; without it, it counts as written today. `old` means that a newer
    document replaced it, so normal answers leave it out.
    """
    name = safe_filename(filename)
    title = " ".join(Path(name).stem.replace("_", " ").split()) or name
    row = {
        "source_file": f"uploads/{user.team_id}/{name}",
        "collection": user.team_id,
        "chroma_collection": COLLECTIONS[user.team_id],
        "access": user.team_id,
        "document_title": title,
        "writer": user.name,
        "classification": "UPLOADED",
        **private_store.age(day or reference_date(), old),
        **dict.fromkeys(BOOL_FIELDS, False),
    }
    sections = _load(name, content, row)
    if sum(len(section.page_content) for section in sections) > MAX_TEXT_CHARS:
        raise InvalidDocument(f"The document has more than {MAX_TEXT_CHARS:,} characters; split it into smaller files")

    chunks = split_documents(sections)
    if user.is_visitor:  # only the text is kept, not the file
        vectors = get_embeddings().embed_documents([chunk.page_content for chunk in chunks])
        try:
            replaced = private_store.save_document(chunks, vectors, user.space, user.team_id)
        except private_store.StorageFull as error:
            raise InvalidDocument(str(error)) from error
    else:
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
