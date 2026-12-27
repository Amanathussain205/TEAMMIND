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
from app.core.limits import LimitReached, spend
from app.core.auth import user_from_token
from app.main import app

pytestmark = pytest.mark.usefixtures("quick_demo_users")
PASSWORD = "correct horse battery"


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


def signup(client, email="sara@example.com", team="sales", name="Sara Khan", password=PASSWORD, **extra):
    return client.post("/auth/signup", json={"name": name, "email": email, "password": password, "team_id": team, **extra})


def code_in(message) -> str:
    return re.search(r"\b\d{6}\b", message[2]).group()


def verify(client, signup_id, code):
    return client.post("/auth/signup/verify", json={"signup_id": signup_id, "code": code})


def join(client, mailbox, **person) -> dict[str, str]:
    signup_id = signup(client, **person).json()["signup_id"]
    body = verify(client, signup_id, code_in(mailbox[-1])).json()
    return {"Authorization": f"Bearer {body['access_token']}"}


def login(client, email, password=PASSWORD):
    return client.post("/auth/login", data={"username": email, "password": password})


def other(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


# ---- email ----

def test_account_exists_only_after_the_code(client, mailbox):
    signup_id = signup(client, email=" Sara@Example.com ").json()["signup_id"]
    assert login(client, "sara@example.com").status_code == 401
    code = code_in(mailbox[0])
    with get_session() as session:
        row = session.scalar(select(SignupRow))
        assert code not in row.code_hash and row.password_hash.startswith("$argon2")
    body = verify(client, signup_id, code).json()
    assert body["user"]["name"] == "Sara Khan" and body["user"]["team_id"] == "sales"
    assert login(client, "SARA@example.com").status_code == 200
    assert login(client, "sara@example.com", "wrong").status_code == 401
    assert verify(client, signup_id, code).status_code == 400  # a code works once


def test_five_wrong_codes_end_the_signup(client, mailbox):
    signup_id = signup(client).json()["signup_id"]
    code = code_in(mailbox[0])
    assert [verify(client, signup_id, other(code)).status_code for _ in range(5)] == [400] * 5
    assert verify(client, signup_id, code).status_code == 400


def test_code_expires(client, mailbox):
    signup_id = signup(client).json()["signup_id"]
    with get_session() as session:
        session.scalar(select(SignupRow)).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert verify(client, signup_id, code_in(mailbox[0])).status_code == 400


def test_code_belongs_to_its_own_signup(client, mailbox):
    """A stranger who signs up with the same address cannot make the owner's code confirm the stranger's password."""
    mine = signup(client).json()["signup_id"]
    signup(client, password="the stranger's password")
    assert verify(client, mine, code_in(mailbox[0])).status_code == 200
    assert login(client, "sara@example.com").status_code == 200
    assert login(client, "sara@example.com", "the stranger's password").status_code == 401


def test_known_email_is_not_revealed(client, mailbox):
    join(client, mailbox)
    again = signup(client, password="another password")
    assert again.status_code == 202 and again.json().keys() == {"signup_id", "sent"}
    assert "already have" in mailbox[-1][1] and not re.search(r"\d{6}", mailbox[-1][2])
    assert login(client, "sara@example.com").status_code == 200


@pytest.mark.parametrize("change", [{"team": "shared"}, {"team": "admin"}, {"password": "short"}, {"email": "no-email"},
                                    {"email": "a@b.com\nBcc: c@d.com"}, {"name": "x"}, {"space": "main"}, {"user_id": "ayesha"}])
def test_bad_signups_are_refused(client, mailbox, change):
    assert signup(client, **change).status_code == 422
    assert mailbox == []


def test_one_mailbox_cannot_be_flooded(client, mailbox):
    assert [signup(client).status_code for _ in range(6)] == [202] * 5 + [429]
    assert len(mailbox) == 5


def test_mail_problem_is_reported(client, monkeypatch):
    def fail(*message):
        raise mail.MailError("We could not send the email.")
    monkeypatch.setattr(accounts, "send_mail", fail)
    assert signup(client).status_code == 503


def test_online_without_a_mail_account_there_is_no_email_signup(client, monkeypatch):
    monkeypatch.setattr(settings, "public_url", "https://teammind.example")
    assert client.get("/auth/options").json()["email"] is False
    assert signup(client).status_code == 404


def test_too_many_wrong_passwords(client, mailbox):
    join(client, mailbox)
    assert [login(client, "sara@example.com", "wrong").status_code for _ in range(10)] == [401] * 10
    assert login(client, "sara@example.com").status_code == 429


def test_page_knows_when_no_email_was_really_sent(client, monkeypatch):
    assert signup(client).json()["sent"] is False
    monkeypatch.setattr(settings, "smtp_user", "team@gmail.com")
    monkeypatch.setattr(settings, "smtp_password", "x")
    assert signup(client).json()["sent"] is True


# ---- what an account may not do ----

def test_changing_team_keeps_the_space_and_ends_the_old_login(client, mailbox):
    sara = join(client, mailbox)
    before = user_from_token(sara["Authorization"].removeprefix("Bearer "))
    assert client.post("/auth/team", json={"team_id": "shared"}, headers=sara).status_code == 422
    assert client.post("/auth/team", json={"team_id": "dev"}).status_code == 401
    body = client.post("/auth/team", json={"team_id": "dev"}, headers=sara).json()
    after = user_from_token(body["access_token"])
    assert (after.team_id, after.space, after.user_id) == ("dev", before.space, before.user_id)
    assert client.get("/auth/me", headers=sara).status_code == 401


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
    assert login(client, "sara@example.com").status_code == 401
    assert signup(client).status_code == 404
    assert client.get("/auth/google/start").status_code == 404
    assert client.post("/auth/google", json={}).status_code == 404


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


def test_google_asks_a_new_person_for_a_team_once(client, google_says):
    assert google_says(client) == "/#google"
    assert client.post("/auth/google", json={}).json() == {"choose_team": True, "name": "Sara Khan"}
    first = client.post("/auth/google", json={"team_id": "dev"}).json()["user"]
    assert first["team_id"] == "dev"
    browser = TestClient(app, follow_redirects=False)
    google_says(browser, email="new-address@gmail.com")  # the permanent ID counts, not the address
    assert browser.post("/auth/google", json={"team_id": "sales"}).json()["user"] == first  # the team stays


def test_google_joins_a_proven_gmail_account(client, mailbox, google_says):
    join(client, mailbox, email="sara@gmail.com")
    google_says(client)
    assert client.post("/auth/google", json={}).json()["user"]["team_id"] == "sales"
    assert login(client, "sara@gmail.com").status_code == 200
    with get_session() as session:
        assert len(session.scalars(select(AccountRow)).all()) == 1


def test_google_does_not_take_over_an_address_it_does_not_run(client, mailbox, google_says):
    join(client, mailbox)
    google_says(client, email="sara@example.com")
    assert client.post("/auth/google", json={}).status_code == 400


@pytest.mark.parametrize("changes", [{"aud": "another-app"}, {"iss": "https://evil.example"}, {"nonce": "old"},
                                     {"email_verified": False}, {"exp": datetime(2020, 1, 1, tzinfo=timezone.utc)}])
def test_wrong_google_answers_are_refused(client, google_says, changes):
    assert google_says(client, **changes) == "/#google-failed"
    assert client.post("/auth/google", json={"team_id": "dev"}).status_code == 400


def test_foreign_or_missing_state_is_refused(client):
    client.get("/auth/google/start")
    for params in ({"code": "c", "state": "forged"}, {"code": "c"}, {"error": "access_denied"}):
        assert client.get("/auth/google/callback", params=params).headers["location"] == "/#google-failed"
        client.get("/auth/google/start")


def test_google_cookie_is_not_a_login_token(client):
    cookie = google.seal("google-person", {"sub": "ayesha", "team_id": "sales"})
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {cookie}"}).status_code == 401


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
