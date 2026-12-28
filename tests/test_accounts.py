"""Accounts on the public demo: email codes, Continue with Google, and what they may not do. Offline and free."""

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import accounts, google, mail
from app.core.config import settings
from app.core.database import AccountRow, SignupRow, UserRow, get_session
from app.core.limits import LimitReached, limit_emails, spend
from app.core.auth import user_from_token
from app.main import app

pytestmark = pytest.mark.usefixtures("quick_demo_users")


@pytest.fixture
def client():
    return TestClient(app, follow_redirects=False)  # a fresh browser without cookies


@pytest.fixture(autouse=True)
def public_demo(monkeypatch):
    for name, value in {"demo_login": True, "public_url": "http://127.0.0.1:8000", "smtp_user": "", "smtp_password": "",
                        "google_client_id": "our-client", "google_client_secret": "secret"}.items():
        monkeypatch.setattr(settings, name, value)


@pytest.fixture(autouse=True)
def mailbox(monkeypatch) -> list[tuple[str, str, str]]:
    sent: list[tuple[str, str, str]] = []
    monkeypatch.setattr(accounts, "send_mail", lambda *message: sent.append(message))
    return sent


def ask(client, email="sara@example.com", **extra):
    return client.post("/auth/email", json={"email": email, **extra})


def code_in(message) -> str:
    return re.search(r"\b\d{6}\b", message[2]).group()


def verify(client, login_id, code):
    return client.post("/auth/email/verify", json={"login_id": login_id, "code": code})


def by_code(client, mailbox, email="sara@example.com"):
    """The whole way: ask for a code, read the email, type the code."""
    return verify(client, ask(client, email).json()["login_id"], code_in(mailbox[-1]))


def organization(client, team="sales", name="ABC Traders", person="Sara Khan", **extra):
    return client.post("/auth/organization", json={"name": name, "team_id": team, "person": person, **extra})


def join(client, mailbox, email="sara@example.com", name="Sara Khan") -> dict[str, str]:
    assert by_code(client, mailbox, email).status_code == 200
    return {"Authorization": f"Bearer {organization(client, person=name).json()['access_token']}"}


def other(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


# ---- email ----

def test_account_exists_only_after_the_code_and_a_place(client, mailbox):
    login_id = ask(client, " Sara@Example.com ").json()["login_id"]
    code = code_in(mailbox[0])
    with get_session() as session:
        assert code not in session.scalar(select(SignupRow)).code_hash
    assert verify(client, login_id, code).json() == {"welcome": {
        "name": "", "email": "sara@example.com", "can_be_invited": True, "invitations": []}}
    assert verify(client, login_id, code).status_code == 400  # a code works once
    user = organization(client).json()["user"]
    assert (user["name"], user["team_id"], user["role"], user["is_admin"]) == ("Sara Khan", "sales", "lead", True)
    assert user["organization"] == "ABC Traders" and "space" not in user


def test_someone_with_an_account_is_logged_in_by_the_code(client, mailbox):
    join(client, mailbox)
    browser = TestClient(app)
    login_id = ask(browser, "SARA@example.com").json()["login_id"]
    code = code_in(mailbox[-1])
    body = verify(browser, login_id, code).json()
    assert body["user"]["name"] == "Sara Khan" and "welcome" not in body
    assert browser.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200
    assert verify(browser, login_id, code).status_code == 400  # a code works once here too


def test_a_name_is_needed_and_google_names_stay(client, mailbox):
    by_code(client, mailbox)
    assert organization(client, person=None).status_code == 400
    assert organization(client, person="<b>").status_code == 422
    assert organization(client).status_code == 200


def test_there_are_no_passwords_on_the_public_site(client, mailbox):
    join(client, mailbox)
    for username in ("sara@example.com", "ayesha"):
        assert client.post("/auth/login", data={"username": username, "password": settings.demo_password}).status_code == 403


def test_five_wrong_codes_end_it(client, mailbox):
    login_id = ask(client).json()["login_id"]
    code = code_in(mailbox[0])
    assert [verify(client, login_id, other(code)).status_code for _ in range(5)] == [400] * 5
    assert verify(client, login_id, code).status_code == 400


def test_code_expires(client, mailbox):
    login_id = ask(client).json()["login_id"]
    with get_session() as session:
        session.scalar(select(SignupRow)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert verify(client, login_id, code_in(mailbox[0])).status_code == 400


def test_code_works_only_in_the_browser_that_asked(client, mailbox):
    """A stranger who asks for a code for the same address gets another ID, which the owner's code does not fit."""
    mine, strangers = ask(client).json()["login_id"], ask(client).json()["login_id"]
    first, second = map(code_in, mailbox)
    if first != second:
        assert verify(client, strangers, first).status_code == 400
    assert verify(client, mine, first).status_code == 200


def test_nobody_can_find_out_who_has_an_account(client, mailbox):
    join(client, mailbox)
    known, unknown = ask(client), ask(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 202 and known.json().keys() == unknown.json().keys()
    assert re.sub(r"\d", "", str(mailbox[-2][1:])) == re.sub(r"\d", "", str(mailbox[-1][1:]))
    wrong = [verify(client, answer.json()["login_id"], other(code_in(message))).json()
             for answer, message in zip((known, unknown), mailbox[-2:])]
    assert wrong[0] == wrong[1]


@pytest.mark.parametrize("change", [{"team_id": "sales"}, {"role": "lead"}, {"password": "secret"}, {"email": "no-email"},
                                    {"email": "a@b.com\nBcc: c@d.com"}, {"space": "main"}, {"user_id": "ayesha"}])
def test_bad_requests_are_refused(client, mailbox, change):
    assert client.post("/auth/email", json={"email": "sara@example.com", **change}).status_code == 422
    assert mailbox == []


def test_one_mailbox_cannot_be_flooded(client, mailbox):
    assert [ask(client).status_code for _ in range(11)] == [202] * 10 + [429]
    assert len(mailbox) == 10


def test_a_stranger_cannot_use_up_someones_codes_alone(mailbox):
    for _ in range(10):
        limit_emails("6.6.6.6", "sara@example.com")
    with pytest.raises(LimitReached):
        limit_emails("6.6.6.6", "sara@example.com")
    limit_emails("7.7.7.7", "sara@example.com")  # Sara, from her own network


def test_mail_problem_is_reported(client, monkeypatch):
    def fail(*message):
        raise mail.MailError("We could not send the email.")
    monkeypatch.setattr(accounts, "send_mail", fail)
    assert ask(client).status_code == 503


def test_online_without_a_mail_account_there_is_no_login_by_email(client, monkeypatch):
    monkeypatch.setattr(settings, "public_url", "https://teammind.example")
    assert client.get("/auth/options").json()["email"] is False
    assert ask(client).status_code == 404


def test_page_knows_when_no_email_was_really_sent(client, monkeypatch):
    assert ask(client).json()["sent"] is False
    monkeypatch.setattr(settings, "smtp_user", "team@gmail.com")
    monkeypatch.setattr(settings, "smtp_password", "x")
    assert ask(client).json()["sent"] is True


# ---- what an account may not do ----

def test_nobody_gets_in_without_proving_an_email(client, mailbox):
    assert organization(client).status_code == 400
    login_id = ask(client).json()["login_id"]
    assert organization(client).status_code == 400  # the code is still missing
    verify(client, login_id, code_in(mailbox[0]))
    for change in ({"team": "shared"}, {"name": ""}, {"name": "<b>x</b>"}, {"space": "main"}, {"is_admin": True}):
        assert organization(client, **change).status_code == 422
    assert organization(client).status_code == 200
    assert organization(client).status_code == 400  # one email, one organization


def test_the_chance_to_create_an_organization_expires(client, mailbox):
    by_code(client, mailbox)
    with get_session() as session:
        session.scalar(select(SignupRow)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert organization(client).status_code == 400


def test_nobody_can_choose_their_own_team_later(client, mailbox):
    assert client.post("/auth/team", json={"team_id": "dev"}, headers=join(client, mailbox)).status_code in (404, 405)


def test_accounts_are_private_and_limited(client, mailbox, monkeypatch):
    sara, omar = join(client, mailbox), join(client, mailbox, email="omar@example.com", name="Omar Ali")
    one, two = (user_from_token(h["Authorization"].removeprefix("Bearer ")) for h in (sara, omar))
    assert one.is_visitor and two.is_visitor and one.space != two.space
    monkeypatch.setattr(settings, "limit_space", 1)
    spend(one, "1.1.1.1")
    with pytest.raises(LimitReached):
        spend(one, "2.2.2.2")


def test_strangers_are_not_listed_as_teammates(client, mailbox):
    sara = join(client, mailbox)
    join(client, mailbox, email="omar@example.com", name="Omar Ali")
    assert client.get("/profile", headers=sara).json()["teammates"] == ["Sara Khan"]


def test_nothing_works_outside_the_public_demo(client, mailbox, monkeypatch):
    sara = join(client, mailbox)
    monkeypatch.setattr(settings, "demo_login", False)
    assert client.get("/auth/me", headers=sara).status_code == 401
    assert ask(client).status_code == 404
    assert client.post("/auth/email/verify", json={"login_id": "x", "code": "123456"}).status_code == 404
    assert client.get("/auth/google/start").status_code == 404
    assert client.post("/auth/google").status_code == 404


# ---- Google ----

@pytest.fixture
def google_says(monkeypatch):
    """Google's answer to the code exchange. The nonce is copied from the sign-in address, like Google does."""
    def prepare(client, **changes):
        query = parse_qs(urlsplit(client.get("/auth/google/start").headers["location"]).query)
        claims = {"iss": "https://accounts.google.com", "aud": "our-client", "sub": "g-1", "email": "sara@gmail.com",
                  "email_verified": True, "name": "Sara Khan", "nonce": query["nonce"][0],
                  "exp": datetime.now(timezone.utc) + timedelta(hours=1), **changes}
        token = jwt.encode(claims, "x" * 32, algorithm="HS256")
        monkeypatch.setattr(google.httpx, "post", lambda url, **kwargs: httpx.Response(
            200, json={"id_token": token}, request=httpx.Request("POST", url)))
        return client.get("/auth/google/callback", params={"code": "c", "state": query["state"][0]}).headers["location"]
    return prepare


def test_google_asks_a_new_person_for_an_organization_once(client, google_says):
    assert google_says(client) == "/#google"
    assert client.post("/auth/google").json() == {"welcome": {
        "name": "Sara Khan", "email": "sara@gmail.com", "can_be_invited": True, "invitations": []}}
    first = organization(client, team="dev").json()["user"]
    assert first["team_id"] == "dev"
    browser = TestClient(app, follow_redirects=False)
    google_says(browser, email="new-address@gmail.com")  # the permanent ID counts, not the address
    assert browser.post("/auth/google").json()["user"] == first


def test_google_joins_a_proven_gmail_account(client, mailbox, google_says):
    join(client, mailbox, email="sara@gmail.com")
    google_says(client)
    assert client.post("/auth/google").json()["user"]["team_id"] == "sales"
    assert by_code(client, mailbox, "sara@gmail.com").json()["user"]["team_id"] == "sales"  # both ways, one account
    with get_session() as session:
        assert len(session.scalars(select(AccountRow)).all()) == 1


def test_a_code_opens_the_account_made_with_google(client, mailbox, google_says):
    google_says(client)
    client.post("/auth/google")
    made = organization(client, person="Someone Else").json()["user"]
    assert made["name"] == "Sara Khan"  # the name Google told counts
    assert by_code(TestClient(app), mailbox, "sara@gmail.com").json()["user"] == made


def test_google_does_not_take_over_an_address_it_does_not_run(client, mailbox, google_says):
    join(client, mailbox)
    google_says(client, email="sara@example.com")
    assert client.post("/auth/google").status_code == 400


@pytest.mark.parametrize("changes", [{"aud": "another-app"}, {"iss": "https://evil.example"}, {"nonce": "old"},
                                     {"email_verified": False}, {"exp": datetime(2020, 1, 1, tzinfo=timezone.utc)}])
def test_wrong_google_answers_are_refused(client, google_says, changes):
    assert google_says(client, **changes) == "/#google-failed"
    assert client.post("/auth/google").status_code == 400


def test_foreign_or_missing_state_is_refused(client):
    client.get("/auth/google/start")
    for params in ({"code": "c", "state": "forged"}, {"code": "c"}, {"error": "access_denied"}):
        assert client.get("/auth/google/callback", params=params).headers["location"] == "/#google-failed"
        client.get("/auth/google/start")


def test_cookies_cannot_be_used_for_something_else(client):
    for purpose in ("google-person", "new-person"):
        cookie = google.seal(purpose, {"sub": "ayesha", "team_id": "sales"})
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {cookie}"}).status_code == 401
    person = {"name": "Eve", "email": "eve@gmail.com", "google_sub": "g-2", "owns_email": True}
    client.cookies.set("tm_new_person", google.seal("google-person", {"person": person}))
    assert organization(client).status_code == 400


def test_google_button_is_hidden_until_it_is_set_up(client, monkeypatch):
    monkeypatch.setattr(settings, "google_client_secret", "")
    assert client.get("/auth/options").json()["google"] is None
    assert client.get("/auth/google/start").status_code == 404


def test_cookies_are_secure_online(client, monkeypatch):
    monkeypatch.setattr(settings, "public_url", "https://teammind.example/")
    response = client.get("/auth/google/start")
    cookie = response.headers["set-cookie"].lower()
    assert all(word in cookie for word in ("httponly", "secure", "samesite=lax", "path=/auth"))
    assert "redirect_uri=https%3A%2F%2Fteammind.example%2Fauth%2Fgoogle%2Fcallback" in response.headers["location"]


# ---- the email itself ----

def test_email_goes_out_over_an_encrypted_connection(monkeypatch):
    sent = {}

    class Server:
        def __init__(self, host, port, **kwargs):
            sent.update(host=host, port=port, context=kwargs["context"])
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def login(self, user, password): sent["password"] = password
        def send_message(self, message): sent["to"] = message["To"]

    monkeypatch.setattr(settings, "smtp_user", "team@gmail.com")
    monkeypatch.setattr(settings, "smtp_password", "abcd efgh ijkl mnop")
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL", Server)
    mail.send_mail("sara@example.com", "Hi", "Text")
    assert sent["port"] == 465 and sent["context"].check_hostname
    assert sent["password"] == "abcdefghijklmnop" and sent["to"] == "sara@example.com"
