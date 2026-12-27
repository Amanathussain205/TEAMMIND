"""PostgreSQL: connection and tables.

Rows a person creates carry their `owner` (user + space) or their `space` + team. The space is
"main" for the demo company on a developer's PC and a random ID for each organization on the public site,
so organizations never see each other's documents, chats, gaps or requests.

Create the tables and demo users with `python -m app.core.seed`. After changing a table here, add a
migration for it (docs/ARCHITECTURE.md, "Changing a table"); a test fails while the two differ.
"""

from datetime import date, datetime, timezone
from functools import lru_cache

from sqlalchemy import (JSON, CheckConstraint, Date, DateTime, Engine, ForeignKey, LargeBinary, String, Text, UniqueConstraint,
                        create_engine, false, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.config import settings

VALID_TEAM = "team_id IN ('dev', 'sales', 'social')"
MEMBER, LEAD = "member", "lead"
VALID_ROLE = "role IN ('member', 'lead')"
# JSONB in PostgreSQL; plain JSON in the SQLite database the tests use.
Json = JSON().with_variant(JSONB(), "postgresql")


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


class OrganizationRow(Base):
    """One organization on the public site. Its three teams share a space, but never each other's documents."""

    __tablename__ = "organizations"

    space: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # Goes up with every document change, so the search indexes notice it (app/retrieval/live_index.py).
    documents_version: Mapped[int] = mapped_column(server_default="0", default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccountRow(Base):
    """What a self-made account has on top of its user row. The demo people have no such row.

    One email is one account, in one organization and (through the user row) in one team.
    """

    __tablename__ = "accounts"
    __table_args__ = (CheckConstraint(VALID_ROLE, name="accounts_valid_role"),)

    user_id: Mapped[str] = mapped_column(ForeignKey("users.user_id", ondelete="CASCADE"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True)
    space: Mapped[str] = mapped_column(ForeignKey("organizations.space", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20), server_default=MEMBER)  # in their team: member or lead
    is_admin: Mapped[bool] = mapped_column(server_default=false())  # manages the organization's people
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InvitationRow(Base):
    """A place in one team, kept for whoever proves that they own this email address."""

    __tablename__ = "invitations"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="invitations_valid_team"),
                      CheckConstraint(VALID_ROLE, name="invitations_valid_role"), UniqueConstraint("space", "email"))

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    space: Mapped[str] = mapped_column(ForeignKey("organizations.space", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(254), index=True)
    team_id: Mapped[str] = mapped_column(String(20))
    role: Mapped[str] = mapped_column(String(20))
    invited_by: Mapped[str] = mapped_column(String(100))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SignupRow(Base):
    """A sign-up by email. Not a user yet, and deleted soon after it expires."""

    __tablename__ = "signups"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    code_hash: Mapped[str] = mapped_column(String(64))
    tries: Mapped[int] = mapped_column(default=0)
    verified: Mapped[bool] = mapped_column(server_default=false(), default=False)  # the code was right
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DocumentChunkRow(Base):
    """One piece of a document that someone on the public site added (app/ingestion/private_store.py)."""

    __tablename__ = "document_chunks"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="document_chunks_valid_team"),
                      UniqueConstraint("space", "chunk_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(ForeignKey("organizations.space", ondelete="CASCADE"), index=True)
    team_id: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(300))
    # Who added the document. Empty when that person has left; then only the team lead may change it.
    added_by: Mapped[str | None] = mapped_column(ForeignKey("users.user_id", ondelete="SET NULL"))
    chunk_id: Mapped[str] = mapped_column(String(340))
    text: Mapped[str] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(Json)  # the chunk's metadata
    embedding: Mapped[bytes] = mapped_column(LargeBinary)  # float32 values


class ProfileRow(Base):
    """One profile per team (tone, terms, preferences), filled by the Profile Builder."""

    __tablename__ = "profiles"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="profiles_valid_team"),)

    team_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    content: Mapped[dict] = mapped_column(Json)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TeamProfileRow(Base):
    """One version of a team's profile on the public site (app/profiles/live.py)."""

    __tablename__ = "team_profiles"
    __table_args__ = (CheckConstraint(VALID_TEAM, name="team_profiles_valid_team"),
                      CheckConstraint("status IN ('draft', 'approved', 'replaced')", name="team_profiles_valid_status"),
                      UniqueConstraint("space", "team_id", "version"))

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(ForeignKey("organizations.space", ondelete="CASCADE"))
    team_id: Mapped[str] = mapped_column(String(20))
    version: Mapped[int]
    status: Mapped[str] = mapped_column(String(20))
    content: Mapped[dict] = mapped_column(Json)
    created_by: Mapped[str] = mapped_column(String(100))
    approved_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def as_utc(moment: datetime) -> datetime:
    """SQLite (the tests) drops the time zone."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class ConversationRow(Base):
    """One saved chat. It belongs to one owner and one team, and is only ever loaded with both."""

    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    team_id: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class MessageRow(Base):
    """One question with its answer. `result` is the full RagAnswer (sources, trace)."""

    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(Json)
    rating: Mapped[str | None] = mapped_column(String(10))  # "up" or "down"
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()


class PreferenceRow(Base):
    """One thing a person asked TeamMind to remember about how they like answers."""

    __tablename__ = "preferences"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(String(120), index=True)
    text: Mapped[str] = mapped_column(String(200))


class GapRow(Base):
    """A question the team's documents could not answer."""

    __tablename__ = "gaps"
    __table_args__ = (UniqueConstraint("space", "team_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(String(40), index=True)
    team_id: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(200))  # the question without case and punctuation
    question: Mapped[str] = mapped_column(Text)
    times: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default="open")  # open, assigned, dismissed, answered
    assignee: Mapped[str | None] = mapped_column(String(50))
    updated_at: Mapped[datetime] = _now()


class RequestRow(Base):
    """A question from one team to another. Only `reply`, once approved, reaches the asking team."""

    __tablename__ = "team_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(String(40), index=True)
    from_team: Mapped[str] = mapped_column(String(20))
    to_team: Mapped[str] = mapped_column(String(20))
    asked_by: Mapped[str] = mapped_column(String(100))
    asked_by_id: Mapped[str | None] = mapped_column(String(50))  # two people can have the same name
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="waiting")  # waiting, approved, declined
    draft: Mapped[dict | None] = mapped_column(Json)  # for the answering team only
    reply: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = _now()


class DecisionRow(Base):
    """What a team decided about one conflict between documents."""

    __tablename__ = "conflict_decisions"
    __table_args__ = (UniqueConstraint("space", "team_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(String(40))
    team_id: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(20))  # first, second, both
    decided_by: Mapped[str] = mapped_column(String(100))


class AuditRow(Base):
    """One line of the change history: who did what, and when. In PostgreSQL a trigger refuses to change or
    delete a line while its organization exists (migration 0004), so not even a bug in this app can rewrite it."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    space: Mapped[str] = mapped_column(ForeignKey("organizations.space", ondelete="CASCADE"), index=True)
    team_id: Mapped[str | None] = mapped_column(String(20))  # None: everyone in the organization may read it
    actor: Mapped[str] = mapped_column(String(100))
    action: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = _now()


class InsightRow(Base):
    """A finished analysis of a team's documents, reused until those documents change."""

    __tablename__ = "insights"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    team_id: Mapped[str] = mapped_column(String(20))
    content: Mapped[dict] = mapped_column(Json)
    created_at: Mapped[datetime] = _now()


class UsageRow(Base):
    """Paid calls per day for one visitor space, one address, or the whole site."""

    __tablename__ = "usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    calls: Mapped[int] = mapped_column(default=0)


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
    return create_engine(url, pool_pre_ping=True, connect_args={
        "connect_timeout": 10,  # a free online database sleeps too and needs a moment to wake up
        "sslmode": settings.db_sslmode,
    })


def get_session() -> Session:
    """Use as `with get_session() as session:`."""
    return Session(get_engine())
