"""Accounts on the public site: how a person proves who they are, and gets a place in one organization.

1. Prove the email: a code by email, or Continue with Google. Whoever has an account is logged in now.
2. New people get a place: join with an invitation for exactly that email, or create an organization and become its admin.

There are no passwords here. Someone who can read the mailbox could reset a password anyway, so the mailbox is the
real key, and what is not stored cannot be stolen.

One email is one account, in one organization and one team. Who may change that later: app/core/people.py.
These accounts exist only while DEMO_LOGIN=true.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import record
from app.core.auth import ACCOUNT_PREFIX, User, find_user, hash_password, new_space
from app.core.config import settings
from app.core.database import (LEAD, MEMBER, AccountRow, InvitationRow, OrganizationRow, SignupRow, UserRow, as_utc,
                               get_session)
from app.core.google import COOKIE_MINUTES, GoogleIdentity
from app.core.limits import limit_accounts, limit_emails
from app.core.mail import send_mail

CODE_MINUTES = 10
MAX_TRIES = 5
TEAM_NAMES = {"dev": "Development", "sales": "Sales", "social": "Social Media"}
WRONG_CODE = "That code is wrong or has expired"
NO_INVITATION = "This invitation no longer works. Please ask your admin for a new one."


class AccountError(Exception):
    """The message is safe to show to the user."""


class NewPerson(BaseModel):
    """Someone whose email is proven but who has no account yet. Kept in a signed cookie for a few minutes."""

    name: str = ""  # Google tells it; after a code by email the person is asked
    email: str
    google_sub: str | None = None
    signup_id: str | None = None  # after a code by email: it can open one account only
    # Nobody but this person can have the mailbox today. Only then may an invitation be used.
    owns_email: bool


def _code_hash(signup_id: str, code: str) -> str:
    # A plain hash of six digits is guessed in a moment; with the server's secret it is not.
    return hmac.new(settings.jwt_secret.encode(), f"{signup_id}:{code}".encode(), hashlib.sha256).hexdigest()


def send_code(email: str, address: str) -> str:
    """Email a code and return the ID that goes with it.

    The same happens whether the email has an account or not, so nobody can use this to find out who is registered.
    The code works only with its ID, which stays in the browser that asked for it.
    """
    limit_emails(address, email)
    login_id, code = secrets.token_urlsafe(24), f"{secrets.randbelow(1_000_000):06d}"
    now = datetime.now(timezone.utc)
    with get_session() as session:
        session.execute(delete(SignupRow).where(SignupRow.expires_at < now))
        session.add(SignupRow(id=login_id, email=email, code_hash=_code_hash(login_id, code),
                              expires_at=now + timedelta(minutes=CODE_MINUTES)))
        session.commit()
    send_mail(email, f"{code} is your TeamMind code",
              f"Your TeamMind code is {code}\n\nIt works once, for {CODE_MINUTES} minutes. Never give it to anyone: "
              "TeamMind will never ask you for it.\n\nIf you did not try to log in, ignore this email.")
    return login_id


def check_code(login_id: str, code: str) -> User | NewPerson:
    """The person's account, or who they are if they have none yet. A code works once and allows five tries."""
    with get_session() as session:
        row = session.get(SignupRow, login_id, with_for_update=True)
        if row is None or row.verified or row.tries >= MAX_TRIES or _expired(row.expires_at):
            raise AccountError(WRONG_CODE)
        if not hmac.compare_digest(row.code_hash, _code_hash(login_id, code)):
            row.tries += 1
            session.commit()
            raise AccountError(WRONG_CODE)
        email = row.email
        account = session.scalar(select(AccountRow.user_id).where(AccountRow.email == email))
        if account:
            session.delete(row)
        else:  # a few minutes to join or create an organization
            row.verified = True
            row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=COOKIE_MINUTES)
        session.commit()
    return _user(account) if account else NewPerson(email=email, signup_id=login_id, owns_email=True)


def _expired(moment: datetime) -> bool:
    return as_utc(moment) < datetime.now(timezone.utc)


def google_user(person: GoogleIdentity) -> User | NewPerson:
    """The person's account, or who they are if they have none yet."""
    with get_session() as session:
        account = session.scalar(select(AccountRow).where(AccountRow.google_sub == person.sub))
        if account:
            return _user(account.user_id)
        account = session.scalar(select(AccountRow).where(AccountRow.email == person.email))
        if account:
            # Join the two only when Google runs the mailbox. Otherwise it may have a new owner by now.
            if not person.owns_email or account.google_sub:
                raise AccountError("This email already has an account. Please log in with a code by email.")
            account.google_sub = person.sub
            session.commit()
            return _user(account.user_id)
    return NewPerson(name=person.name, email=person.email, google_sub=person.sub, owns_email=person.owns_email)


def invitations_for(person: NewPerson) -> list[dict]:
    """What this person may join. Someone whose mailbox is not certain never learns that they were invited."""
    if not person.owns_email:
        return []
    with get_session() as session:
        rows = session.execute(
            select(InvitationRow, OrganizationRow.name).join(OrganizationRow, OrganizationRow.space == InvitationRow.space)
            .where(InvitationRow.email == person.email, InvitationRow.expires_at > datetime.now(timezone.utc))
            .order_by(InvitationRow.expires_at.desc())).all()
        return [{"id": row.id, "organization": name, "invited_by": row.invited_by, "team_id": row.team_id, "role": row.role}
                for row, name in rows]


def create_organization(person: NewPerson, name: str, team_id: str, address: str) -> User:
    """A new organization with an empty space. The person becomes its admin and leads the team they pick."""
    limit_accounts(address)
    with get_session() as session:
        space = new_space()
        session.add(OrganizationRow(space=space, name=name))
        return _create(session, person, space, team_id, LEAD, is_admin=True, action=f"created the organization {name}")


def join_organization(person: NewPerson, invitation_id: str, address: str) -> User:
    """Use an invitation. The organization, team and role come from it, never from the browser."""
    limit_accounts(address)
    with get_session() as session:
        invitation = session.get(InvitationRow, invitation_id)
        # One lock for every change to an organization's people, so two at once cannot break a rule.
        if invitation is None or session.get(OrganizationRow, invitation.space, with_for_update=True) is None:
            raise AccountError(NO_INVITATION)
        invitation = session.get(InvitationRow, invitation_id, populate_existing=True)  # it may have been cancelled meanwhile
        if invitation is None or not person.owns_email or invitation.email != person.email or _expired(invitation.expires_at):
            raise AccountError(NO_INVITATION)
        space, team_id, role = invitation.space, invitation.team_id, invitation.role
        if role == LEAD and lead_of(session, space, team_id):
            role = MEMBER  # the team got its lead in the meantime
        session.delete(invitation)
        return _create(session, person, space, team_id, role, is_admin=False, action=f"joined {TEAM_NAMES[team_id]}")


def lead_of(session: Session, space: str, team_id: str) -> UserRow | None:
    return session.scalar(select(UserRow).join(AccountRow, AccountRow.user_id == UserRow.user_id)
                          .where(AccountRow.space == space, AccountRow.role == LEAD, UserRow.team_id == team_id))


def _create(session: Session, person: NewPerson, space: str, team_id: str, role: str, is_admin: bool, action: str) -> User:
    user_id = ACCOUNT_PREFIX + secrets.token_hex(8)
    if not person.name:
        raise AccountError("Please enter your name.")
    if not person.google_sub:
        signup = session.get(SignupRow, person.signup_id, with_for_update=True)
        if signup is None or not signup.verified or _expired(signup.expires_at):
            raise AccountError("Signing up took too long. Please start again.")
        session.delete(signup)
    password_hash = hash_password(secrets.token_urlsafe(32))  # of a random text that nobody knows: accounts have no password
    try:
        session.add(UserRow(user_id=user_id, name=person.name, team_id=team_id, password_hash=password_hash))
        session.flush()  # the account row points to the user and the organization
        session.add(AccountRow(user_id=user_id, email=person.email, google_sub=person.google_sub, space=space, role=role,
                               is_admin=is_admin))
        record(session, User(user_id=user_id, name=person.name, team_id=team_id, space=space), action)
        session.commit()
    except IntegrityError as error:
        session.rollback()
        raise AccountError("This email already has an account. Please log in.") from error
    return _user(user_id)


def _user(user_id: str) -> User:
    found = find_user(user_id)
    if found is None:
        raise AccountError("This account is not available")
    return found[0]
