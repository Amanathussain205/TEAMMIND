"""One organization with several people: who gets in, who may change what, and what stays apart. Offline and free."""

from datetime import datetime, timedelta, timezone
from secrets import token_hex

import pytest
from langchain_core.language_models import FakeListChatModel
from sqlalchemy import func, select

from app.core import people
from app.core.accounts import AccountError, NewPerson, create_organization, invitations_for, join_organization
from app.core.auth import User, find_user
from app.core.config import settings
from app.core.database import AccountRow, Base, InvitationRow, get_session
from app.core.mail import MailError
from app.rag import chain
from tests.helpers import clear_caches, client, events, login_of, make_docx, use_temporary_index

pytestmark = pytest.mark.usefixtures("quick_demo_users")


@pytest.fixture(autouse=True)
def public_site(tmp_path, monkeypatch):
    use_temporary_index(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "demo_login", True)
    monkeypatch.setattr(chain, "SCORE_THRESHOLD", -1.0)  # fake vectors have no meaning
    monkeypatch.setattr(chain, "answer_llm", lambda: FakeListChatModel(responses=["Ready in May. [1]"]))
    yield
    clear_caches()


def proven(name: str, owns_email: bool = True, email: str = "") -> NewPerson:
    return NewPerson(name=name, email=email or f"{name.lower()}@gmail.com", google_sub=token_hex(8), owns_email=owns_email)


def found(name: str, team: str = "dev") -> User:
    return create_organization(proven(name), f"{name} Ltd", team, token_hex(4))


def invite(admin: User, name: str, team: str = "sales", role: str = "member"):
    return client.post("/people/invitations", headers=login_of(admin),
                       json={"email": f"{name}@Gmail.com", "team_id": team, "role": role})


def bring(admin: User, name: str, team: str = "sales", role: str = "member") -> User:
    assert invite(admin, name, team, role).status_code == 201
    person = proven(name)
    return join_organization(person, invitations_for(person)[0]["id"], token_hex(4))


def place(admin: User, person: User, **changes):
    now = find_user(person.user_id)[0]
    body = {"team_id": now.team_id, "role": now.role, "is_admin": now.is_admin, **changes}
    return client.patch(f"/people/{person.user_id}", json=body, headers=login_of(admin))


def add(user: User, name: str, text: str) -> str:
    response = client.post("/documents/upload", files={"file": (name, make_docx(("Heading 2", "Plan"), ("Normal", text)))},
                           headers=login_of(user))
    assert response.status_code == 201, response.text
    return response.json()["source"]


def titles(user: User) -> list[str]:
    return [d["title"] for d in client.get("/documents", headers=login_of(user)).json()]


def ask(user: User, question: str) -> dict:
    return events(client.post("/chat/stream", json={"question": question}, headers=login_of(user)))[-1]["result"]


@pytest.fixture
def abc() -> dict[str, User]:
    amanat = found("Amanat")
    return {"amanat": amanat, "sara": bring(amanat, "Sara"), "bilal": bring(amanat, "Bilal", role="lead")}


# ---- getting in ----

def test_an_invited_person_lands_in_the_chosen_team(abc):
    sara, bilal = abc["sara"], abc["bilal"]
    assert (sara.space, sara.team_id, sara.role, sara.is_admin) == (abc["amanat"].space, "sales", "member", False)
    assert (bilal.role, bilal.is_admin) == ("lead", False)
    page = client.get("/people", headers=login_of(sara)).json()
    assert page["organization"] == "Amanat Ltd" and [p["name"] for p in page["people"]] == ["Amanat", "Bilal", "Sara"]
    assert client.get("/profile", headers=login_of(sara)).json()["teammates"] == ["Bilal", "Sara"]


def test_an_invitation_works_only_for_its_own_email():
    amanat = found("Amanat")
    invite(amanat, "Sara")
    invitation = invitations_for(proven("Sara"))[0]["id"]
    eve, unsure = proven("Eve"), proven("Sara", owns_email=False)
    assert invitations_for(eve) == invitations_for(unsure) == []
    for person in (eve, unsure):
        with pytest.raises(AccountError):
            join_organization(person, invitation, "1.1.1.1")
    assert join_organization(proven("Sara"), invitation, "1.1.1.1").space == amanat.space
    with pytest.raises(AccountError):  # it works once
        join_organization(proven("Sara"), invitation, "1.1.1.1")


def test_an_old_or_cancelled_invitation_does_not_work():
    amanat = found("Amanat")
    for name in ("Sara", "Bilal"):
        invite(amanat, name)
    sara, bilal = (invitations_for(proven(name))[0]["id"] for name in ("Sara", "Bilal"))
    assert client.delete(f"/people/invitations/{bilal}", headers=login_of(amanat)).status_code == 204
    with get_session() as session:
        session.get(InvitationRow, sara).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert client.get("/people", headers=login_of(amanat)).json()["invitations"] == []
    for name, invitation in (("Sara", sara), ("Bilal", bilal)):
        assert invitations_for(proven(name)) == []
        with pytest.raises(AccountError):
            join_organization(proven(name), invitation, "1.1.1.1")


def test_a_second_invitation_replaces_the_first(abc):
    invite(abc["amanat"], "Hina", "sales")
    waiting = invite(abc["amanat"], "Hina", "social", "lead").json()["invitations"]
    assert [(i["email"], i["team_id"], i["role"]) for i in waiting] == [("hina@gmail.com", "social", "lead")]
    assert invite(abc["amanat"], "Sara").status_code == 409  # already here
    assert invite(abc["amanat"], "Omar", "social", "lead").status_code == 409  # Hina is to be the lead


def test_an_account_elsewhere_is_not_revealed_and_cannot_be_pulled_over(abc):
    omar = found("Omar")
    assert invite(abc["amanat"], "Omar").status_code == 201
    person = proven("Omar")
    with pytest.raises(AccountError, match="already in use"):
        join_organization(person, invitations_for(person)[0]["id"], "1.1.1.1")
    assert find_user(omar.user_id)[0].space == omar.space


# ---- the email to an invited person ----

@pytest.fixture
def mailbox(monkeypatch) -> list[tuple[str, str, str, str]]:
    sent: list[tuple[str, str, str, str]] = []
    monkeypatch.setattr(people, "send_mail", lambda *message: sent.append(message))
    monkeypatch.setattr(people, "mail_connected", lambda: True)
    monkeypatch.setattr(settings, "public_url", "https://teammind.example")
    return sent


def test_an_invited_person_gets_an_email_with_a_link_to_create_an_account(mailbox):
    assert invite(found("Amanat"), "Sara", "social").json()["emailed"] is True
    (to, subject, text, html), = mailbox
    assert to == "sara@gmail.com" and subject == "You are invited to the Social Media team on TeamMind"
    for version in (text, html):
        assert "Amanat has invited you to join the Social Media team of Amanat Ltd" in version
        assert "https://teammind.example/#invited" in version and "sara@gmail.com" in version
    link = text.split("Create your account: ")[1].split()[0]
    assert "sara" not in link  # no personal data and no secret in the address


def test_an_unsent_email_does_not_lose_the_invitation(mailbox, monkeypatch):
    def broken(*message):
        raise MailError("no")
    monkeypatch.setattr(people, "send_mail", broken)
    answer = invite(found("Amanat"), "Sara").json()
    assert answer["emailed"] is False and [i["email"] for i in answer["invitations"]] == ["sara@gmail.com"]


def test_names_cannot_turn_the_email_into_advertising(mailbox):
    admin = create_organization(proven("Visit evil.example now", email="eve@gmail.com"), "Prize at www.evil.example", "dev", "9.9.9.9")
    invite(admin, "Sara")
    assert not any("evil" in part for part in mailbox[0])
    plain = create_organization(proven("Tom", email="tom@gmail.com"), "Fish & Chips", "dev", "9.9.9.9")
    invite(plain, "Hina")
    assert "Fish & Chips" in mailbox[1][2] and "Fish &amp; Chips" in mailbox[1][3]


def test_the_number_of_invitation_emails_is_limited(mailbox):
    amanat = found("Amanat")
    assert [invite(amanat, "Sara").json()["emailed"] for _ in range(4)] == [True, True, True, False]
    assert invite(amanat, "Bilal").json()["emailed"] is True  # another person is not affected
    assert len(mailbox) == 4


def test_only_the_invited_person_learns_that_their_email_is_taken(mailbox):
    amanat, omar = found("Amanat"), found("Omar", "sales")
    taken, free = invite(amanat, "Omar", "social").json(), invite(amanat, "Hina", "social").json()
    assert taken["emailed"] == free["emailed"] and set(taken) == set(free)
    assert "already has a TeamMind account" in mailbox[0][2] and "already has" not in mailbox[1][2]
    notice, = client.get("/people/invited", headers=login_of(omar)).json()
    assert (notice["organization"], notice["team_id"], notice["invited_by"]) == ("Amanat Ltd", "social", "Amanat")
    assert find_user(omar.user_id)[0].team_id == "sales"  # nothing moved
    assert client.get("/people/invited", headers=login_of(amanat)).json() == []
    assert client.get("/people/invited").status_code == 401


def test_someone_who_may_not_own_the_mailbox_gets_no_notice(mailbox):
    omar = create_organization(proven("Omar", owns_email=False, email="omar@firm.example"), "Omar Ltd", "dev", "1.1.1.1")
    client.post("/people/invitations", headers=login_of(found("Amanat")),
                json={"email": "omar@firm.example", "team_id": "social", "role": "member"})
    assert client.get("/people/invited", headers=login_of(omar)).json() == []


# ---- rules, called directly without the website ----

def test_only_an_admin_manages_people(abc):
    invitation = invite(abc["amanat"], "Hina").json()["invitations"][0]["id"]
    for person in (abc["sara"], abc["bilal"]):  # a member and a team lead
        assert client.get("/people", headers=login_of(person)).json()["invitations"] == []
        assert invite(person, "Eve").status_code == 403
        assert place(person, person, team_id="dev").status_code == 403
        assert place(person, person, is_admin=True).status_code == 403
        assert client.delete(f"/people/{abc['amanat'].user_id}", headers=login_of(person)).status_code == 403
        assert client.delete(f"/people/invitations/{invitation}", headers=login_of(person)).status_code == 403
        assert client.patch("/people/organization", json={"name": "Mine"}, headers=login_of(person)).status_code == 403
        assert client.delete("/auth/organization", headers=login_of(person)).status_code == 403
    assert client.get("/people").status_code == 401


def test_an_admin_has_no_power_in_another_organization(abc):
    omar = found("Omar")
    invitation = invite(abc["amanat"], "Hina").json()["invitations"][0]["id"]
    assert place(omar, abc["sara"], team_id="dev").status_code == 404
    assert client.delete(f"/people/{abc['sara'].user_id}", headers=login_of(omar)).status_code == 404
    assert client.delete(f"/people/invitations/{invitation}", headers=login_of(omar)).status_code == 404
    assert [p["name"] for p in client.get("/people", headers=login_of(omar)).json()["people"]] == ["Omar"]


def test_a_move_works_at_once_and_ends_the_old_login(abc):
    old = login_of(abc["sara"])
    assert place(abc["amanat"], abc["sara"], team_id="social").json() is None
    assert client.get("/auth/me", headers=old).status_code == 401
    assert find_user(abc["sara"].user_id)[0].team_id == "social"
    login = place(abc["amanat"], abc["amanat"], team_id="sales", role="member").json()  # the admin stays logged in
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {login['access_token']}"}).json()["team_id"] == "sales"


def test_one_team_has_one_lead(abc):
    refused = place(abc["amanat"], abc["sara"], role="lead")
    assert refused.status_code == 409 and "Bilal" in refused.json()["detail"]
    assert place(abc["amanat"], abc["bilal"], role="member").status_code == 200
    assert place(abc["amanat"], abc["sara"], role="lead").status_code == 200


def test_who_joins_as_lead_becomes_a_member_if_the_team_got_one(abc):
    invite(abc["amanat"], "Hina", "social", "lead")
    assert place(abc["amanat"], abc["sara"], team_id="social", role="lead").status_code == 200
    person = proven("Hina")
    assert join_organization(person, invitations_for(person)[0]["id"], "1.1.1.1").role == "member"


def test_an_organization_always_keeps_an_admin(abc):
    amanat, bilal = abc["amanat"], abc["bilal"]
    assert place(amanat, amanat, is_admin=False).status_code == 409
    assert client.delete("/auth/account", headers=login_of(amanat)).status_code == 409
    assert place(amanat, bilal, is_admin=True).status_code == 200
    assert client.delete("/auth/account", headers=login_of(amanat)).status_code == 204
    assert client.get("/auth/me", headers=login_of(amanat)).status_code == 401
    assert place(bilal, bilal, is_admin=False).status_code == 409


def test_bad_input_is_refused(abc):
    for change in ({"team_id": "shared"}, {"role": "boss"}, {"space": "main"}):
        assert place(abc["amanat"], abc["sara"], **change).status_code == 422
    assert client.post("/people/invitations", json={"email": "no-email", "team_id": "dev", "role": "member"},
                       headers=login_of(abc["amanat"])).status_code == 422


def test_an_organization_has_a_largest_size(abc, monkeypatch):
    monkeypatch.setattr(people, "MAX_PEOPLE", 4)
    assert [invite(abc["amanat"], name).status_code for name in ("Hina", "Omar")] == [201, 409]


def test_the_admin_can_rename_the_organization(abc):
    assert client.patch("/people/organization", json={"name": "ABC Traders"}, headers=login_of(abc["amanat"])).status_code == 204
    assert client.get("/auth/me", headers=login_of(abc["sara"])).json()["organization"] == "ABC Traders"


def test_there_is_no_people_page_on_a_developers_pc(monkeypatch):
    monkeypatch.setattr(settings, "demo_login", False)
    assert client.get("/people").status_code == 404


# ---- documents and chats ----

def test_a_team_shares_its_documents_and_nobody_else_sees_them(abc):
    amanat, sara, bilal = abc["amanat"], abc["sara"], abc["bilal"]
    source = add(amanat, "Launch.docx", "The launch code name is Falcon.")
    add(bilal, "Prices.docx", "The price is 10.")
    assert titles(sara) == titles(bilal) == ["Prices"] and titles(amanat) == ["Launch"]
    stranger = found("Omar", "dev")  # the same team name in another organization
    for person in (sara, stranger):
        assert client.get("/documents/text", params={"source": source}, headers=login_of(person)).status_code == 404
        assert client.delete("/documents", params={"source": source}, headers=login_of(person)).status_code == 404
        answer = ask(person, "What is the launch code name in Launch?")
        assert "Falcon" not in str(answer) and "Launch" not in [s["document_title"] for s in answer["sources"]]
    assert ask(sara, "What is the price?")["sources"][0]["document_title"] == "Prices"


def test_old_chats_are_hidden_after_a_move_and_come_back(abc):
    sara = abc["sara"]
    ask(sara, "When?")
    chat = client.get("/chats", headers=login_of(sara)).json()[0]["id"]
    assert client.get("/chats", headers=login_of(abc["bilal"])).json() == []  # not even the lead reads them
    assert client.get(f"/chats/{chat}", headers=login_of(abc["bilal"])).status_code == 404
    place(abc["amanat"], sara, team_id="dev")
    moved = find_user(sara.user_id)[0]
    assert client.get("/chats", headers=login_of(moved)).json() == []
    assert client.get(f"/chats/{chat}", headers=login_of(moved)).status_code == 404
    place(abc["amanat"], sara, team_id="sales")
    assert [c["id"] for c in client.get("/chats", headers=login_of(sara)).json()] == [chat]


def test_a_removed_person_is_gone_but_their_documents_stay(abc):
    sara = abc["sara"]
    add(sara, "Notes.docx", "Call the client on Monday.")
    ask(sara, "When?")
    client.post("/preferences", json={"text": "Short answers"}, headers=login_of(sara))
    assert client.delete(f"/people/{sara.user_id}", headers=login_of(abc["amanat"])).status_code == 204
    assert client.get("/auth/me", headers=login_of(sara)).status_code == 401
    assert titles(abc["bilal"]) == ["Notes"]
    with get_session() as session:
        for name in ("conversations", "messages", "preferences"):
            assert session.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0
    assert invitations_for(proven("Sara")) == []  # the used invitation does not let them back in


def test_deleting_an_organization_removes_all_of_it_and_nothing_else(abc):
    omar = found("Omar", "sales")
    add(omar, "Mine.docx", "Mine.")
    add(abc["sara"], "Notes.docx", "Ours.")
    ask(abc["bilal"], "When?")
    invite(abc["amanat"], "Hina")
    assert client.delete("/auth/organization", headers=login_of(abc["amanat"])).status_code == 204
    assert client.get("/auth/me", headers=login_of(abc["sara"])).status_code == 401
    assert titles(omar) == ["Mine"]
    with get_session() as session:
        assert session.scalars(select(AccountRow.user_id)).all() == [omar.user_id]
        for name, table in Base.metadata.tables.items():
            if "space" in table.c:
                assert set(session.scalars(select(table.c.space))) <= {omar.space}, name
        for name in ("conversations", "messages", "invitations"):
            assert session.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == 0
