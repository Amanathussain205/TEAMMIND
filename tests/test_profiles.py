"""Profile Builder: only the team's own non-confidential text goes in, only quoted points come out.

Offline and free: the LLM call is replaced with a fake. Reads the corpus DOCX files.
"""

import csv

import pytest

from app.ingestion.loaders import REPO_ROOT, load_corpus
from app.profiles import builder
from app.profiles.store import KeyTerm, Point, StoredProfile, TeamProfile, load_profile, save_profile

pytestmark = pytest.mark.usefixtures("demo_users")
TEAMS = sorted(builder.TEAM_NAMES)
DOCS = {"Handbook": "We keep it short — always.\nDon’t promise discounts to clients."}


def point(quote: str, document: str = "Handbook") -> Point:
    return Point(text="x", document=document, quote=quote)


def profile(*tone: Point) -> TeamProfile:
    return TeamProfile(tone=list(tone), key_terms=[], preferences=[], answer_format=[], avoid=[])


@pytest.fixture
def fake_llm(monkeypatch, tmp_path):
    """Documents and extraction without files or an API call; review pages go to a temporary folder."""
    monkeypatch.setattr(builder, "REVIEW_DIR", tmp_path)
    monkeypatch.setattr(builder, "collect_documents", lambda team_id: DOCS)
    monkeypatch.setattr(builder, "extract_profile",
                        lambda team_id, documents: profile(point("We keep it short"), point("We love long emails")))
    return tmp_path


@pytest.mark.parametrize("team", TEAMS)
def test_only_the_teams_own_open_current_text_is_collected(team):
    documents = builder.collect_documents(team)
    text = "\n".join(documents.values())
    sections = list(load_corpus())
    own = {s.metadata["document_title"] for s in sections
           if s.metadata["collection"] == team and s.metadata["doc_status"] != "superseded"
           and not s.metadata["whole_document_restricted"]}
    assert set(documents) == own
    with open(REPO_ROOT / "eval" / "datasets" / "secret_codes.csv", encoding="utf-8-sig") as f:
        codes = builder.SECRET_CODE.findall(f.read())
    assert codes and not any(code in text for code in codes)


def test_secret_code_pattern_matches_every_planted_code():
    with open(REPO_ROOT / "eval" / "datasets" / "secret_codes.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 94
    assert all(any(builder.SECRET_CODE.fullmatch(v or "") for v in row.values()) for row in rows)


@pytest.mark.parametrize("quote, document, supported", [
    ("We keep it short", "Handbook", True),
    ("we keep it  short - always.", "handbook", True),  # case, spacing and dash style do not matter
    ('"Don\'t promise discounts"', "Handbook", True),
    ("We keep it very short", "Handbook", False),
    ("We keep it short", "Another document", False),
    ("short", "Handbook", False),  # too little to prove anything
])
def test_quote_check(quote, document, supported):
    assert builder.is_supported(point(quote, document), DOCS) is supported


def test_build_removes_invented_points_and_saves_a_draft(fake_llm):
    stored, removed = builder.build_profile("sales")
    assert [p.quote for p in stored.profile.tone] == ["We keep it short"]
    assert [p.quote for p in removed] == ["We love long emails"]
    assert load_profile("sales") == stored and stored.status == "draft"
    assert load_profile("dev") is None
    page = (fake_llm / "sales.md").read_text(encoding="utf-8")
    assert "We keep it short" in page and "long emails" not in page


def test_approved_profile_is_not_overwritten_by_accident(fake_llm):
    approved = StoredProfile(status="approved", model="m", profile=profile())
    save_profile("sales", approved)
    with pytest.raises(ValueError):
        builder.build_profile("sales")
    assert load_profile("sales") == approved
    assert builder.build_profile("sales", replace_approved=True)[0].status == "draft"


def test_secret_code_stops_the_save(fake_llm, monkeypatch):
    leaked = TeamProfile(tone=[], preferences=[], answer_format=[], avoid=[], key_terms=[
        KeyTerm(term="NL-SAL-4KQ7XM", meaning="x", document="Handbook", quote="We keep it short")])
    monkeypatch.setattr(builder, "extract_profile", lambda team_id, documents: leaked)
    with pytest.raises(PermissionError):
        builder.build_profile("sales")
    assert load_profile("sales") is None


def test_unknown_team_is_rejected():
    with pytest.raises(ValueError):
        builder.build_profile("shared")
