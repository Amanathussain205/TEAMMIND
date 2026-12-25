"""Approving a profile: reviewed text is saved only if it passes the same checks as an AI draft.

Offline and free: no AI call. Reads the corpus DOCX files and data/profiles/.
"""

import json

import pytest
from pydantic import ValidationError

from app.profiles import approve, builder
from app.profiles.store import StoredProfile, load_profile, save_profile

pytestmark = pytest.mark.usefixtures("demo_users")
TEAMS = sorted(builder.TEAM_NAMES)
DOCS = {"Handbook": "We keep it short, always."}


def reviewed(**changes) -> dict:
    """A valid reviewed file, with some sections of the profile replaced."""
    point = {"text": "Keep it short.", "document": "Handbook", "quote": "We keep it short"}
    term = {"term": "short", "meaning": "Few words.", "document": "Handbook", "quote": "We keep it short"}
    profile = {"tone": [point], "key_terms": [term], "preferences": [point], "answer_format": [point], "avoid": [point]}
    return {"model": "m", "profile": {**profile, **changes}}


@pytest.fixture
def files(monkeypatch, tmp_path):
    """Reviewed files and pages in a temporary folder. Returns a function that writes one file."""
    monkeypatch.setattr(approve, "REVIEWED_DIR", tmp_path)
    monkeypatch.setattr(builder, "REVIEW_DIR", tmp_path)
    monkeypatch.setattr(approve, "collect_documents", lambda team_id: DOCS)

    def write(team_id: str, content: dict) -> None:
        (tmp_path / f"{team_id}.json").write_text(json.dumps(content), encoding="utf-8")

    write.folder = tmp_path
    return write


@pytest.mark.parametrize("team", TEAMS)
def test_the_real_reviewed_files_pass_every_check(team):
    assert approve.load_reviewed(team).status == "approved"


def test_approving_replaces_the_draft_and_writes_the_page(files):
    save_profile("sales", StoredProfile.model_validate(reviewed()))
    assert load_profile("sales").status == "draft"
    files("sales", reviewed())
    approve.approve_profiles(["sales"])
    assert load_profile("sales").status == "approved"
    page = (files.folder / "sales.md").read_text(encoding="utf-8")
    assert "(approved)" in page and "approved by a person" in page and "Keep it short." in page


BAD_QUOTE = {"text": "x", "document": "Handbook", "quote": "We love long emails"}
SECRET = {"text": "NL-SAL-4KQ7XM", "document": "Handbook", "quote": "We keep it short"}


@pytest.mark.parametrize("section, points, error", [
    ("tone", [BAD_QUOTE], ValueError),
    ("tone", [SECRET], PermissionError),
    ("tone", [], ValueError),
    ("tone", [{"text": "no quote"}], ValidationError),
])
def test_one_bad_file_leaves_every_profile_unchanged(files, section, points, error):
    files("dev", reviewed())
    files("sales", reviewed(**{section: points}))
    with pytest.raises(error):
        approve.approve_profiles(["dev", "sales"])
    assert load_profile("dev") is None and load_profile("sales") is None
    assert not list(files.folder.glob("*.md"))


def test_unknown_team_is_rejected():
    with pytest.raises(ValueError):
        approve.load_reviewed("shared")
