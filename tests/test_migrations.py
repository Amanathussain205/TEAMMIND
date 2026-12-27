"""Alembic migrations: the tables they build, and what happens to accounts that already exist.

Offline: an in-memory database stands in for PostgreSQL (tests/conftest.py).
"""

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.auth import find_user
from app.core.config import settings
from app.core.database import AccountRow, Base, DocumentChunkRow, OrganizationRow, UserRow, get_session
from app.core.migrate import upgrade_database

OLD_ACCOUNTS = """
    INSERT INTO users (user_id, name, team_id, password_hash) VALUES
        ('bilal', 'Bilal', 'dev', 'x'), ('acc-1', 'Sara', 'sales', 'x'), ('acc-2', 'Ali', 'dev', 'x');
    INSERT INTO accounts (user_id, email, space) VALUES
        ('acc-1', 'sara@example.com', 'v1'), ('acc-2', 'ali@example.com', 'v2');
    INSERT INTO document_chunks (space, team_id, source, chunk_id, text, details, embedding) VALUES
        ('v1', 'sales', 'uploads/sales/prices.docx', 'c1', 'The price is 10', '{}', '')
"""


@pytest.fixture
def old_database(test_database):
    """A database from before organizations, with a demo person, two accounts and one document."""
    upgrade_database(test_database, "0001")
    with test_database.begin() as connection:
        for statement in OLD_ACCOUNTS.split(";"):
            connection.execute(text(statement))
    return test_database


def test_the_migrations_build_the_tables_the_code_expects(test_database):
    upgrade_database(test_database)
    with test_database.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_every_old_account_gets_its_own_organization_and_keeps_its_documents(old_database, monkeypatch):
    monkeypatch.setattr(settings, "demo_login", True)
    upgrade_database(old_database)
    upgrade_database(old_database)  # safe to repeat
    with get_session() as session:
        names = {row.space: row.name for row in session.scalars(select(OrganizationRow))}
        assert names == {"v1": "Sara's organization", "v2": "Ali's organization"}  # and none for the demo person
        assert session.scalars(select(DocumentChunkRow.text).where(DocumentChunkRow.space == "v1")).all() == ["The price is 10"]
    sara = find_user("acc-1")[0]
    assert (sara.space, sara.team_id, sara.role, sara.is_admin) == ("v1", "sales", "lead", True)


def test_people_can_share_an_organization_and_start_without_any_power(old_database, monkeypatch):
    monkeypatch.setattr(settings, "demo_login", True)
    upgrade_database(old_database)
    with get_session() as session:
        session.add(UserRow(user_id="acc-3", name="Hina", team_id="social", password_hash="x"))
        session.flush()
        session.add(AccountRow(user_id="acc-3", email="hina@example.com", space="v1"))
        session.commit()
    hina = find_user("acc-3")[0]
    assert (hina.space, hina.role, hina.is_admin) == ("v1", "member", False)


@pytest.mark.parametrize("change", ["role = 'boss'", "email = 'ali@example.com'"])
def test_the_database_refuses_an_unknown_role_and_a_second_account_for_one_email(old_database, change):
    upgrade_database(old_database)
    with pytest.raises(IntegrityError), old_database.begin() as connection:
        connection.execute(text(f"UPDATE accounts SET {change} WHERE user_id = 'acc-1'"))
