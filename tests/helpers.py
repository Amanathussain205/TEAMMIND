"""Small helpers shared by the website feature tests."""

import json
from io import BytesIO
from secrets import token_hex

import docx
from fastapi.testclient import TestClient
from langchain_core.embeddings import DeterministicFakeEmbedding

from app.core import accounts
from app.core.auth import User, create_access_token
from app.core.config import settings
from app.core.database import get_session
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
    """Headers of a new self-made account in the team of this demo person; `current` moves that account instead."""
    team = next(u.team_id for u in DEMO_USERS if u.user_id == username)
    if current:
        response = client.post("/auth/team", json={"team_id": team}, headers=current)
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['access_token']}"}
    with get_session() as session:
        user = accounts._create(session, "Visitor", f"{token_hex(4)}@example.com", team, "no password")
    return {"Authorization": f"Bearer {create_access_token(user)}"}


def events(response) -> list[dict]:
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]
