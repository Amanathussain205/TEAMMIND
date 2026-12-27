"""Small helpers shared by the website feature tests."""

import json
from io import BytesIO
from secrets import token_hex

import docx
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding

from app.core import accounts, people
from app.core.auth import User, create_access_token, user_from_token
from app.core.config import settings
from app.core.seed import DEMO_USERS
from app.ingestion import indexer, uploads
from app.main import app
from app.retrieval import retriever

client = TestClient(app)
PEOPLE = {"dev": "bilal", "sales": "ayesha", "social": "zara"}


def clear_caches():
    for cached in (retriever._store, retriever._embeddings, retriever._keyword_index):
        cached.cache_clear()


def use_temporary_index(tmp_path, monkeypatch):
    """An empty Chroma folder and fake embeddings: free, and the real index is never touched."""
    monkeypatch.setattr(settings, "chroma_dir", str(tmp_path / "chroma"))
    monkeypatch.setattr(uploads, "UPLOAD_DIR", tmp_path / "uploads")
    for module in (indexer, retriever, uploads):
        monkeypatch.setattr(module, "get_embeddings", lambda: DeterministicFakeEmbedding(size=32))
    clear_caches()


def make_docx(*blocks: tuple[str, str]) -> bytes:
    document = docx.Document()
    for style, text in blocks:
        document.add_paragraph(text, style=style)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def add_document(team: str, name: str, *blocks: tuple[str, str]) -> None:
    uploads.index_upload(name, make_docx(*blocks), User(user_id=PEOPLE[team], name="Test", team_id=team))
    retriever.refresh_keyword_index()


def headers(username: str) -> dict[str, str]:
    body = client.post("/auth/login", data={"username": username, "password": settings.demo_password}).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def visitor(username: str, current: dict[str, str] | None = None) -> dict[str, str]:
    """Headers of a new account with its own organization, in the team of this demo person; `current` moves that
    account instead."""
    team = next(u.team_id for u in DEMO_USERS if u.user_id == username)
    if current:
        user = user_from_token(current["Authorization"].removeprefix("Bearer "))
        return login_of(people.change_person(user, user.user_id, team, "lead", True))
    person = accounts.NewPerson(name="Visitor", email=f"{token_hex(4)}@example.com", google_sub=token_hex(8), owns_email=True)
    return login_of(accounts.create_organization(person, "Bakery", team, token_hex(4)))


def login_of(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def events(response) -> list[dict]:
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]
