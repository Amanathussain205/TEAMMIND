"""PostgreSQL: connection and tables (users, team profiles).

Create the tables and demo users with `python -m app.core.seed`.
"""

from datetime import datetime
from functools import lru_cache

from sqlalchemy import JSON, CheckConstraint, DateTime, Engine, String, create_engine, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.config import settings

VALID_TEAM = "team_id IN ('dev', 'sales', 'social')"


class Base(DeclarativeBase):
    pass


class UserRow(Base):
    """One person. The database itself refuses a team that does not exist."""

    __tablename__ = "users"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="users_valid_team"),)

    user_id: Mapped[str] = mapped_column(String(50), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    team_id: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(255))


class ProfileRow(Base):
    """One profile per team (tone, terms, preferences), filled by the Profile Builder."""

    __tablename__ = "profiles"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="profiles_valid_team"),)

    team_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    # JSONB in PostgreSQL; plain JSON in the SQLite database the tests use.
    content: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


@lru_cache
def get_engine() -> Engine:
    """One shared connection pool, opened on first use."""
    url = URL.create(
        "postgresql+psycopg",
        username=settings.db_user,
        password=settings.db_password or None,
        host=settings.db_host,
        port=settings.db_port,
        database=settings.db_name,
    )
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def get_session() -> Session:
    """Use as `with get_session() as session:`."""
    return Session(get_engine())
