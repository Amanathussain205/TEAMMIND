"""The public site's package: the packed index and the one-time database preparation. Offline and free."""

import shutil

import chromadb
import pytest

from app.core import prepare_online
from app.core.config import settings
from app.ingestion.indexer import COLLECTIONS, PACKED_INDEX
from app.ingestion.loaders import load_corpus
from app.ingestion.splitter import split_documents

ONLINE = "DB_HOST=db.example.test\nDB_PORT=5432\nDB_NAME=online\nDB_USER=owner\nDB_PASSWORD=test-only\n"


@pytest.fixture(scope="module")
def packed(tmp_path_factory):
    """Every packed collection as {chunk ID: text}, read from a copy because opening an index changes it."""
    folder = tmp_path_factory.mktemp("packed") / "index"
    shutil.copytree(PACKED_INDEX, folder)
    client = chromadb.PersistentClient(path=str(folder))
    return {name: dict(zip(*[client.get_collection(name).get()[key] for key in ("ids", "documents")]))
            for name in COLLECTIONS.values()}


def test_packed_index_is_exactly_the_corpus(packed):
    """Nothing missing, nothing old, and no uploaded file. If this fails: python -m app.ingestion.indexer --pack"""
    expected = {name: {} for name in COLLECTIONS.values()}
    for chunk in split_documents(list(load_corpus())):
        expected[COLLECTIONS[chunk.metadata["collection"]]][chunk.id] = chunk.page_content
    assert packed == expected


@pytest.fixture
def online_file(tmp_path):
    def write(text: str):
        path = tmp_path / ".env.online"
        path.write_text(text, encoding="utf-8")
        return path
    return write


@pytest.mark.parametrize("text, message", [
    (ONLINE.replace("test-only", ""), "DB_PASSWORD"),
    (ONLINE.replace("db.example.test", "localhost"), "this computer"),
])
def test_incomplete_or_local_settings_are_refused(online_file, text, message):
    with pytest.raises(SystemExit, match=message):
        prepare_online.read_online(online_file(text))


def test_missing_file_is_explained(tmp_path):
    with pytest.raises(SystemExit, match="is missing"):
        prepare_online.read_online(tmp_path / ".env.online")


def test_preparation_uses_only_the_online_database_and_the_packed_index(online_file, monkeypatch):
    for name in ("db_host", "db_port", "db_name", "db_user", "db_password", "db_sslmode", "chroma_dir"):
        monkeypatch.setattr(settings, name, getattr(settings, name))  # put back after the test
    monkeypatch.setattr(prepare_online, "ONLINE_FILE", online_file(ONLINE))
    monkeypatch.setattr(prepare_online.read_online, "__defaults__", (prepare_online.ONLINE_FILE,))
    local_index, seen = settings.chroma_dir, []

    def record(team_id=None):
        seen.append((settings.db_host, settings.db_sslmode, settings.chroma_dir))
        return []

    monkeypatch.setattr("app.core.seed.seed", record)
    monkeypatch.setattr("app.profiles.approve.approve_profiles", lambda teams: record() or teams)
    monkeypatch.setattr("app.rag.insights.prepare", record)
    prepare_online.main()

    assert len(seen) == 5  # tables, profiles and three teams
    assert {(host, ssl) for host, ssl, _ in seen} == {("db.example.test", "require")}
    assert not {index for *_, index in seen} & {local_index, str(PACKED_INDEX)}
