"""The public site's package and its one-time database preparation. Offline and free."""

import os
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import prepare_online
from app.core.config import settings
from app.core.database import (AccountRow, ConversationRow, GapRow, InsightRow, MessageRow, ProfileRow, UserRow,
                               get_session)
from app.ingestion.loaders import REPO_ROOT
from app.main import Website
from tests.helpers import visitor

ONLINE = "DB_HOST=db.example.test\nDB_PORT=5432\nDB_NAME=online\nDB_USER=owner\nDB_PASSWORD=test-only\n"
DEMO_WORDS = re.compile(r"nimbleleaf|shelfsense|dukaan|al-noor|green valley|bilal|ayesha|kamran|fictional", re.IGNORECASE)


# ---- the package ----

def test_the_demo_company_is_not_in_the_package():
    recipe = (REPO_ROOT / "Dockerfile.vercel").read_text(encoding="utf-8")
    copied = re.findall(r"^COPY (?!--from)(.+) \S+$", recipe, re.MULTILINE)
    assert copied == ["frontend/package.json frontend/package-lock.json", "frontend/", "requirements.txt", "app/"]
    assert "ENV DEMO_LOGIN=true" in recipe
    sent = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {line for line in sent if line.startswith("!")} == {"!app", "!frontend", "!requirements.txt"}
    assert not (REPO_ROOT / "deploy" / "index").exists()


def test_the_website_does_not_mention_the_demo_company():
    files = [f for f in (REPO_ROOT / "frontend" / "src").rglob("*")
             if f.suffix in (".ts", ".tsx", ".js", ".css") and ".test." not in f.name]
    assert files and [f.name for f in files if DEMO_WORDS.search(f.read_text(encoding="utf-8"))] == []


def test_a_browser_never_keeps_an_old_page_after_an_update(tmp_path):
    """The host gives every file the same date, so two versions of the same length look the same to a browser."""
    def publish(name: str, text: str) -> None:
        (tmp_path / name).write_text(text, encoding="utf-8")
        os.utime(tmp_path / name, (1_540_000_000, 1_540_000_000))

    (tmp_path / "assets").mkdir()
    publish("index.html", "script-old")
    publish("assets/app-1.js", "same")
    browser = TestClient(Website(directory=tmp_path, html=True))
    page, script = browser.get("/"), browser.get("/assets/app-1.js")
    publish("index.html", "script-new")
    again = browser.get("/", headers={"If-None-Match": page.headers["etag"], "If-Modified-Since": "Sat, 20 Oct 2018 01:46:40 GMT"})
    assert (again.status_code, again.text) == (200, "script-new")
    # The host answers "not changed" by itself when these stay the same.
    assert again.headers["etag"] != page.headers["etag"] and "last-modified" not in again.headers
    assert browser.get("/assets/app-1.js", headers={"If-None-Match": script.headers["etag"]}).status_code == 304


# ---- the online database ----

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


def test_preparation_uses_only_the_online_database(online_file, monkeypatch, test_database):
    for name in ("db_host", "db_port", "db_name", "db_user", "db_password", "db_sslmode"):
        monkeypatch.setattr(settings, name, getattr(settings, name))  # put back after the test
    values = prepare_online.read_online(online_file(ONLINE))
    monkeypatch.setattr(prepare_online, "read_online", lambda: values)
    seen = []
    monkeypatch.setattr(prepare_online, "get_engine", lambda: seen.append((settings.db_host, settings.db_sslmode)) or test_database)
    prepare_online.main()
    assert seen == [("db.example.test", "require")]


def everything() -> dict[str, list]:
    with get_session() as session:
        return {row.__tablename__: session.scalars(select(column)).all() for row, column in (
            (UserRow, UserRow.name), (ProfileRow, ProfileRow.team_id), (InsightRow, InsightRow.key),
            (ConversationRow, ConversationRow.title), (MessageRow, MessageRow.question), (GapRow, GapRow.question))}


@pytest.fixture
def mixed_database(quick_demo_users, monkeypatch):
    """The demo company, an old visitor who entered without an account, and one real account."""
    monkeypatch.setattr(settings, "demo_login", True)
    visitor("ayesha")
    with get_session() as session:
        account = session.scalar(select(AccountRow))
        for name, space, person in (("demo", "main", "ayesha"), ("old", "v-old", "ayesha"), ("mine", account.space, account.user_id)):
            chat = ConversationRow(owner=f"{space}:{person}", team_id="sales", title=name)
            session.add(chat)
            session.flush()
            session.add(MessageRow(conversation_id=chat.id, question=name, result={}))
            session.add(GapRow(space=space, team_id="sales", key=name, question=name))
        session.add(ProfileRow(team_id="sales", content={}))
        session.add(InsightRow(key="demo", team_id="sales", content={}))
        session.commit()


def test_only_the_demo_company_is_removed(mixed_database):
    assert prepare_online.remove_demo_company(confirm=lambda _: "yes")
    left = {"users": ["Visitor"], "profiles": [], "insights": [], "conversations": ["mine"], "messages": ["mine"], "gaps": ["mine"]}
    assert everything() == left
    with get_session() as session:  # an analysis an account made later is not touched
        session.add(InsightRow(key="later", team_id="sales", content={}))
        session.commit()
    assert prepare_online.remove_demo_company(confirm=lambda _: pytest.fail("nothing to ask"))
    assert everything() == {**left, "insights": ["later"]}


def test_nothing_is_removed_without_a_yes(mixed_database):
    before = everything()
    assert not prepare_online.remove_demo_company(confirm=lambda _: "")
    assert everything() == before
