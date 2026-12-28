"""Team profiles on the public site: drafted from the team's open documents, approved by its lead, kept in versions.

Offline and free: the AI call is replaced with a fake.
"""

from secrets import token_hex

import pytest
from sqlalchemy import select

from app.core import accounts, people
from app.core.auth import User
from app.core.config import settings
from app.core.database import AuditRow, TeamProfileRow, get_session
from app.profiles import live
from app.profiles.live import LIVE_SECTIONS, LiveProfile
from app.profiles.prompt import style_section
from app.profiles.store import KeyTerm, Point
from app.rag import voice
from tests.helpers import clear_caches, client, headers, login_of, use_temporary_index, visitor
from tests.test_private_space import add, user_of

pytestmark = pytest.mark.usefixtures("quick_demo_users")
GUIDE = (("Heading 2", "Goals"), ("Normal", "We want every guest to leave happy."),
         ("Heading 2", "Rules"), ("Normal", "The baker decides on every new recipe."),
         ("Heading 2", "Rent"), ("Normal", "CONFIDENTIAL — The bakery rent is 900 euros a month until June."))


def profile(**sections) -> LiveProfile:
    return LiveProfile(**{name: sections.get(name, []) for name in LIVE_SECTIONS})


GOOD = Point(text="Make every guest happy", document="Guide", quote="every guest to leave happy")
INVENTED = Point(text="Grow fast", document="Guide", quote="we will open ten new shops")


@pytest.fixture(autouse=True)
def public_site(tmp_path, monkeypatch):
    use_temporary_index(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "demo_login", True)
    seen = {}

    def fake(instructions, form, team_name, documents, approved=""):
        seen.update(documents=documents, team=team_name, approved=approved)
        return profile(goals=[GOOD, INVENTED], key_terms=[KeyTerm(term="Naan-o", meaning="The daily bread", document="Guide",
                                                                 quote="The baker decides on every")])

    monkeypatch.setattr(live, "ask_for_profile", fake)
    yield seen
    clear_caches()


@pytest.fixture
def boss():
    who = visitor("ayesha")
    add(who, "Guide.docx", GUIDE)
    return who


def colleague(admin, team: str, role: str = "member") -> dict[str, str]:
    """Someone else in the same organization."""
    person = accounts.NewPerson(name="Colleague", email=f"{token_hex(4)}@gmail.com", google_sub=token_hex(8), owns_email=True)
    people.invite(user_of(admin), person.email, team, role, "1.1.1.1")
    return login_of(accounts.join_organization(person, accounts.invitations_for(person)[0]["id"], token_hex(4)))


def show(who) -> dict:
    return client.get("/team-profile", headers=who).json()


def approve(who, content=None):
    return client.post("/team-profile/approve", json=content or show(who)["draft"]["content"], headers=who)


def test_a_draft_is_built_only_from_open_text_and_real_quotes(boss, public_site):
    draft = client.post("/team-profile/draft", headers=boss).json()
    assert draft["removed"] == 1 and [p["text"] for p in draft["draft"]["content"]["goals"]] == [GOOD.text]
    assert public_site["team"] == "Sales" and "guest" in str(public_site["documents"])
    assert "900" not in str(public_site["documents"])  # the confidential passage stays out
    assert draft["approved"] is None and draft["in_answers"] is False


def test_only_the_lead_changes_it_and_members_see_only_what_is_approved(boss):
    client.post("/team-profile/draft", headers=boss)
    member = colleague(boss, "sales")
    seen = show(member)
    assert seen["draft"] is None and seen["approved"] is None and seen["versions"] == []
    content = show(boss)["draft"]["content"]
    for answer in (client.post("/team-profile/draft", headers=member), client.put("/team-profile/draft", json=content, headers=member),
                   approve(member, content), client.delete("/team-profile/draft", headers=member),
                   client.post("/team-profile/versions/1/draft", headers=member)):
        assert answer.status_code == 403
    assert approve(boss).status_code == 200
    assert show(member)["approved"]["content"]["goals"][0]["text"] == GOOD.text


def test_other_teams_and_organizations_see_nothing(boss):
    client.post("/team-profile/draft", headers=boss)
    approve(boss)
    for other in (colleague(boss, "dev", role="lead"), visitor("ayesha")):
        assert show(other)["approved"] is None and show(other)["versions"] == []
        assert client.post("/team-profile/versions/1/draft", headers=other).status_code == 409


def test_versions_are_kept_and_an_old_one_can_come_back(boss):
    client.post("/team-profile/draft", headers=boss)
    approve(boss)
    client.post("/team-profile/versions/1/draft", headers=boss)
    changed = show(boss)["draft"]["content"]
    changed["goals"][0]["text"] = "Make every guest smile"
    assert client.put("/team-profile/draft", json=changed, headers=boss).status_code == 200
    assert show(boss)["approved"]["content"]["goals"][0]["text"] == GOOD.text  # saving is not approving
    approve(boss)
    now = show(boss)
    assert now["approved"]["version"] == 2 and [v["status"] for v in now["versions"]] == ["approved", "replaced"]
    client.post("/team-profile/versions/1/draft", headers=boss)
    assert show(boss)["draft"]["content"]["goals"][0]["text"] == GOOD.text and show(boss)["draft"]["version"] == 3
    client.delete("/team-profile/draft", headers=boss)
    assert show(boss)["draft"] is None and approve(boss, changed).status_code == 409
    with get_session() as session:
        lines = session.scalars(select(AuditRow.action).where(AuditRow.team_id == "sales")).all()
    assert sum("approved version" in line for line in lines) == 2 and any("deleted the draft" in line for line in lines)


def test_a_later_draft_keeps_what_the_lead_approved(boss, public_site, monkeypatch):
    content = client.post("/team-profile/draft", headers=boss).json()["draft"]["content"]
    content["goals"][0]["text"] = "Make every guest smile"
    content["policies"] = [{"text": "Always greet first", "document": "", "quote": ""}]
    approve(boss, content)
    again = profile(goals=[Point(text="make every guest  SMILE", document="Guide", quote=GOOD.quote)])
    monkeypatch.setattr(live, "ask_for_profile", lambda *args, **values: again)
    nothing = client.post("/team-profile/draft", headers=boss)
    assert nothing.status_code == 409 and "nothing to add" in nothing.json()["detail"] and show(boss)["draft"] is None

    def adds(*args, approved):
        public_site["approved"] = approved
        return profile(policies=[Point(text="The baker decides on recipes", document="Guide", quote="The baker decides on every")])

    monkeypatch.setattr(live, "ask_for_profile", adds)
    draft = client.post("/team-profile/draft", headers=boss).json()["draft"]["content"]
    assert [p["text"] for p in draft["goals"]] == ["Make every guest smile"]
    assert [p["text"] for p in draft["policies"]] == ["Always greet first", "The baker decides on recipes"]
    assert "Make every guest smile" in public_site["approved"] and "Always greet first" in public_site["approved"]


def test_the_instructions_have_exactly_one_gap(boss):
    """A stray brace in the instructions would break the paid call, and the fake would hide it."""
    from langchain_core.prompts import ChatPromptTemplate
    assert ChatPromptTemplate.from_messages([("system", live.LIVE_PROMPT)]).input_variables == ["approved"]


def test_nobody_can_invent_a_source_or_save_an_empty_point(boss):
    client.post("/team-profile/draft", headers=boss)
    content = show(boss)["draft"]["content"]
    content["policies"] = [INVENTED.model_dump(), {"text": "Always greet first", "document": "", "quote": ""}]
    assert approve(boss, content).status_code == 200
    assert [(p["text"], p["document"], p["quote"]) for p in show(boss)["approved"]["content"]["policies"]] == [
        ("Grow fast", "", ""), ("Always greet first", "", "")]
    client.post("/team-profile/draft", headers=boss)
    for bad in ([{"text": "  ", "document": "", "quote": ""}], [{"text": "x" * 500, "document": "", "quote": ""}],
                [{"text": "x", "document": "", "quote": ""}] * 16):
        assert approve(boss, {**content, "policies": bad}).status_code == 409


def test_a_deleted_document_takes_its_quotes_along(boss):
    client.post("/team-profile/draft", headers=boss)
    approve(boss)
    source = client.get("/documents", headers=boss).json()[0]["source"]
    client.delete("/documents", params={"source": source}, headers=boss)
    goal = show(boss)["approved"]["content"]["goals"][0]
    assert goal == {"text": GOOD.text, "document": "", "quote": ""}


def test_without_open_text_nothing_is_paid(monkeypatch):
    who = visitor("ayesha")
    paid = []
    monkeypatch.setattr("app.api.profiles.spend", lambda *args: paid.append(args))
    assert client.post("/team-profile/draft", headers=who).status_code == 422
    add(who, "Secret.docx", (("Heading 2", "Rent"), ("Normal", "CONFIDENTIAL — The rent is 900 euros a month.")))
    assert client.post("/team-profile/draft", headers=who).status_code == 422
    assert paid == []


def test_the_profile_reaches_a_prompt_only_when_approved_and_switched_on(boss):
    user: User = user_of(boss)
    client.post("/team-profile/draft", headers=boss)
    assert style_section("sales", "Sales", user.space) == ""
    approve(boss)
    text = style_section("sales", "Sales", user.space)
    assert "Naan-o: The daily bread" in text and GOOD.quote not in text
    assert style_section("dev", "Development", user.space) == ""
    assert settings.profile_in_prompt is False


def test_voice_questions_know_the_teams_words(boss, monkeypatch):
    client.post("/team-profile/draft", headers=boss)
    approve(boss)
    heard = {}

    class Fake:
        audio = transcriptions = property(lambda self: self)

        def create(self, **values):
            heard.update(values)
            return type("Text", (), {"text": "hello"})

    monkeypatch.setattr(voice, "_client", Fake)
    voice.transcribe(b"x", "webm", "sales", user_of(boss).space)
    assert "Naan-o" in heard["keywords"]
    voice.transcribe(b"x", "webm", "dev", user_of(boss).space)
    assert "Naan-o" not in heard["keywords"]


def test_it_goes_with_the_organization(boss):
    client.post("/team-profile/draft", headers=boss)
    assert client.delete("/auth/organization", headers=boss).status_code == 204
    with get_session() as session:
        assert session.scalars(select(TeamProfileRow)).all() == []


def test_the_demo_company_has_its_own_way(monkeypatch):
    monkeypatch.setattr(settings, "demo_login", False)
    assert client.get("/team-profile", headers=headers("ayesha")).status_code == 404
