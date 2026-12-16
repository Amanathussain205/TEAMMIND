"""Users in the database: hashed passwords, safe seeding, and tokens checked against the user's row.

Offline: an in-memory database stands in for PostgreSQL (tests/conftest.py).
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.api import auth as auth_api
from app.core.auth import InvalidToken, authenticate, create_access_token, user_from_token
from app.core.config import settings
from app.core.database import ProfileRow, UserRow, get_session
from app.core.seed import DEMO_USERS, seed, set_password
from app.main import app

pytestmark = pytest.mark.usefixtures("demo_users")


def test_passwords_are_stored_only_as_hashes():
    with get_session() as session:
        hashes = [row.password_hash for row in session.scalars(select(UserRow))]
    assert len(set(hashes)) == len(DEMO_USERS)  # same password, but every hash has its own salt
    assert all(h.startswith("$argon2") and settings.demo_password not in h for h in hashes)


def test_seeding_again_adds_nothing_and_keeps_changed_passwords():
    set_password("ayesha", "her own password")
    assert seed() == 0
    assert authenticate("ayesha", "her own password").team_id == "sales"
    assert authenticate("ayesha", settings.demo_password) is None
    assert authenticate("kamran", settings.demo_password) is not None


def test_set_password_for_unknown_user_fails():
    with pytest.raises(ValueError):
        set_password("nobody", "x")


def test_token_stops_working_when_the_user_changes_team_or_is_deleted():
    token = create_access_token(authenticate("ayesha", settings.demo_password))
    with get_session() as session:
        session.get(UserRow, "ayesha").team_id = "dev"
        session.commit()
    with pytest.raises(InvalidToken):
        user_from_token(token)
    with get_session() as session:
        session.delete(session.get(UserRow, "ayesha"))
        session.commit()
    with pytest.raises(InvalidToken):
        user_from_token(token)


@pytest.mark.parametrize("row", [
    UserRow(user_id="eve", name="Eve", team_id="finance", password_hash="x"),
    ProfileRow(team_id="shared", content={}),
])
def test_database_refuses_an_unknown_team(row):
    with get_session() as session:
        session.add(row)
        with pytest.raises(IntegrityError):
            session.commit()


def test_profile_round_trip():
    with get_session() as session:
        session.add(ProfileRow(team_id="sales", content={"tone": ["warm"]}))
        session.commit()
    with get_session() as session:
        row = session.get(ProfileRow, "sales")
        assert row.content == {"tone": ["warm"]} and row.updated_at is not None


def test_stopped_database_gives_a_clear_503(monkeypatch):
    def down(*args):
        raise OperationalError("SELECT", {}, Exception("host and user details"))

    monkeypatch.setattr(auth_api, "authenticate", down)
    response = TestClient(app).post("/auth/login", data={"username": "ayesha", "password": "x"})
    assert response.status_code == 503
    assert "details" not in response.text
