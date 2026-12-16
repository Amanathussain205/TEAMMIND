"""Document upload: a file goes into the uploader's own team collection and nowhere else.

Offline and free: fake embeddings and a temporary Chroma folder, so neither the OpenAI key
nor the real index is used.
"""

import zipfile
from io import BytesIO

import docx
import pytest
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding

from app.api import documents as documents_api
from app.core.config import settings
from app.ingestion import indexer, uploads
from app.main import app
from app.retrieval import retriever

pytestmark = pytest.mark.usefixtures("demo_users")
client = TestClient(app)
TEAM_USERS = {"dev": "bilal", "sales": "ayesha", "social": "zara"}


def clear_caches():
    for cached in (retriever._store, retriever._embeddings, retriever._keyword_index):
        cached.cache_clear()


@pytest.fixture(autouse=True)
def temporary_index(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "chroma_dir", str(tmp_path / "chroma"))
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path / "uploads")
    for module in (indexer, retriever):
        monkeypatch.setattr(module, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    clear_caches()
    yield tmp_path
    clear_caches()


def make_docx(*blocks: tuple[str, str]) -> bytes:
    """A DOCX from (style, text) pairs, e.g. ("Heading 2", "Pricing")."""
    document = docx.Document()
    for style, text in blocks:
        document.add_paragraph(text, style=style)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def upload(username: str, content: bytes, filename: str = "Launch_Plan.docx", **form):
    login = client.post("/auth/login", data={"username": username, "password": settings.demo_password})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    return client.post("/documents/upload", files={"file": (filename, content)}, data=form, headers=headers)


def stored(team: str) -> dict:
    return indexer.get_vector_store(indexer.COLLECTIONS[team]).get()


def found_text(team: str, question: str = "What is the launch plan?") -> str:
    return "\n".join(d.page_content for d in retriever.get_retriever(team).invoke(question))


def test_upload_needs_a_login():
    assert client.post("/documents/upload", files={"file": ("a.docx", b"x")}).status_code == 401


@pytest.mark.parametrize("team", TEAM_USERS)
def test_upload_is_stored_only_in_the_users_team(team):
    response = upload(TEAM_USERS[team], make_docx(("Heading 2", "Plan"), ("Normal", "Launch on Monday.")))
    assert response.status_code == 201
    assert response.json()["team_id"] == team
    for other in indexer.COLLECTIONS:
        assert len(stored(other)["ids"]) == (1 if other == team else 0)


def test_client_cannot_choose_the_team():
    response = upload("ayesha", make_docx(("Normal", "Sales only.")), team_id="dev", collection="shared")
    assert response.json()["team_id"] == "sales"
    assert stored("dev")["ids"] == stored("shared")["ids"] == []


def test_other_teams_cannot_find_an_upload():
    for team, user in TEAM_USERS.items():
        upload(user, make_docx(("Heading 2", "Plan"), ("Normal", f"The launch codeword is {team}-secret.")))
    for team in TEAM_USERS:
        text = found_text(team)
        assert f"{team}-secret" in text
        assert not any(f"{other}-secret" in text for other in TEAM_USERS if other != team)


def test_keyword_index_sees_a_new_upload_without_restart():
    upload("bilal", make_docx(("Normal", "First file.")), "first.docx")
    found_text("dev")  # builds and caches the keyword index
    upload("bilal", make_docx(("Normal", "Ticket SS-9999.")), "second.docx")
    _, chunks = retriever._keyword_index("dev")
    assert any("SS-9999" in chunk.page_content for chunk in chunks)


def test_same_file_name_replaces_the_old_version():
    sections = [block for i in range(3) for block in (("Heading 2", f"Part {i}"), ("Normal", f"Old text {i}."))]
    assert upload("bilal", make_docx(*sections)).json()["replaced"] is False
    assert len(stored("dev")["ids"]) == 3
    assert upload("bilal", make_docx(("Heading 2", "Part 0"), ("Normal", "New text."))).json()["replaced"] is True
    documents = stored("dev")["documents"]
    assert len(documents) == 1 and "New text." in documents[0]


def test_failed_embedding_keeps_the_old_version(monkeypatch):
    class BrokenEmbedding(DeterministicFakeEmbedding):
        def embed_documents(self, texts):
            raise RuntimeError("API down")

    upload("bilal", make_docx(("Normal", "Old text.")))
    monkeypatch.setattr(indexer, "get_embeddings", lambda: BrokenEmbedding(size=32))
    with pytest.raises(RuntimeError):
        upload("bilal", make_docx(("Normal", "New text.")))
    monkeypatch.setattr(indexer, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    assert "Old text." in stored("dev")["documents"][0]


def test_text_before_the_first_heading_is_kept():
    upload("bilal", make_docx(("Normal", "Opening words."), ("Heading 2", "Plan"), ("Normal", "Details.")))
    assert [m["section"] for m in sorted(stored("dev")["metadatas"], key=lambda m: m["section_index"])] == [
        uploads.INTRO_HEADING, "Plan"]


def test_confidential_paragraph_is_flagged():
    content = make_docx(("Heading 2", "Plan"), ("Normal", "Open."), ("Normal", "CONFIDENTIAL — Closed."))
    assert upload("bilal", content).json()["confidential_chunks"] == 1


def test_original_file_is_kept_inside_the_team_folder(temporary_index):
    content = make_docx(("Normal", "Hello."))
    response = upload("bilal", content, "..\\..\\sales/evil?.docx")
    assert response.json()["source"] == "uploads/dev/evil_.docx"
    assert (temporary_index / "uploads" / "dev" / "evil_.docx").read_bytes() == content


def zip_bytes() -> bytes:
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("hello.txt", "not a Word file")
    return buffer.getvalue()


@pytest.mark.parametrize("filename, content, status", [
    ("notes.pdf", b"%PDF", 415),
    ("broken.docx", b"not a zip file", 422),
    ("zip.docx", zip_bytes(), 422),
    ("empty.docx", make_docx(), 422),
    (" .docx", make_docx(("Normal", "Hi.")), 422),
    ("long.docx", make_docx(("Normal", "word " * 10_000)), 422),
])
def test_bad_files_are_rejected(filename, content, status):
    assert upload("bilal", content, filename).status_code == status
    assert stored("dev")["ids"] == []


def test_size_limits(monkeypatch):
    content = make_docx(("Normal", "Hi."))
    monkeypatch.setattr(uploads, "MAX_UNZIPPED_BYTES", 10)
    assert upload("bilal", content).status_code == 422
    monkeypatch.setattr(documents_api, "MAX_UPLOAD_BYTES", 10)
    assert upload("bilal", content).status_code == 413
