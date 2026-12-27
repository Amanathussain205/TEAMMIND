"""Accounts people create themselves on the public site: by email with a code, or with Google.

Each new account gets its own organization, as its admin and the lead of its team. The organization's space
starts empty. It still has one person, so people may pick and change their team: every team in the space is
their own. These accounts exist only while DEMO_LOGIN=true.

Nobody becomes a user before their email is proven: until then they are only a row in `signups`.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import ACCOUNT_PREFIX, User, find_user, hash_password, new_space
from app.core.config import settings
from app.core.database import (LEAD, AccountRow, ConversationRow, DecisionRow, DocumentChunkRow, GapRow, InsightRow, MessageRow,
                               OrganizationRow, PreferenceRow, RequestRow, SignupRow, UserRow, get_session)
from app.core.google import GoogleIdentity
from app.core.limits import limit_accounts, limit_emails
from app.core.mail import send_mail

CODE_MINUTES = 10
MAX_TRIES = 5
WRONG_CODE = "That code is wrong or has expired"


class AccountError(Exception):
    """The message is safe to show to the user."""


def _code_hash(signup_id: str, code: str) -> str:
    # A plain hash of six digits is guessed in a moment; with the server's secret it is not.
    return hmac.new(settings.jwt_secret.encode(), f"{signup_id}:{code}".encode(), hashlib.sha256).hexdigest()


def start_signup(name: str, email: str, password: str, team_id: str, address: str) -> str:
    """Email a code and return the ID that goes with it.

    The answer is the same when the email already has an account, so nobody can use this to find
    out who is registered. The owner of the mailbox gets a hint instead of a code.
    """
    limit_emails(address, email)
    signup_id, code = secrets.token_urlsafe(24), f"{secrets.randbelow(1_000_000):06d}"
    password_hash = hash_password(password)
    now = datetime.now(timezone.utc)
    with get_session() as session:
        session.execute(delete(SignupRow).where(SignupRow.expires_at < now))
        known = session.scalar(select(AccountRow.user_id).where(AccountRow.email == email)) is not None
        if not known:
            session.add(SignupRow(id=signup_id, email=email, name=name, team_id=team_id, password_hash=password_hash,
                                  code_hash=_code_hash(signup_id, code), expires_at=now + timedelta(minutes=CODE_MINUTES)))
        session.commit()
    if known:
        send_mail(email, "You already have a TeamMind account",
                  "Someone tried to create a TeamMind account with this email address, but you already have one.\n\n"
                  "Log in with your password or with Google. If this was not you, ignore this email.")
    else:
        send_mail(email, f"{code} is your TeamMind code",
                  f"Your TeamMind code is {code}\n\nIt works for {CODE_MINUTES} minutes. "
                  "If you did not create an account, ignore this email.")
    return signup_id


def finish_signup(signup_id: str, code: str) -> User:
    """Check the code and create the account."""
    with get_session() as session:
        row = session.get(SignupRow, signup_id, with_for_update=True)
        if row is None or row.tries >= MAX_TRIES or _expired(row.expires_at):
            raise AccountError(WRONG_CODE)
        if not hmac.compare_digest(row.code_hash, _code_hash(signup_id, code)):
            row.tries += 1
            session.commit()
            raise AccountError(WRONG_CODE)
        session.delete(row)
        return _create(session, row.name, row.email, row.team_id, row.password_hash)


def _expired(moment: datetime) -> bool:
    if moment.tzinfo is None:  # SQLite (the tests) drops the time zone
        moment = moment.replace(tzinfo=timezone.utc)
    return moment < datetime.now(timezone.utc)


def _create(session: Session, name: str, email: str, team_id: str, password_hash: str, google_sub: str | None = None) -> User:
    user_id = ACCOUNT_PREFIX + secrets.token_hex(8)
    try:
        session.add(UserRow(user_id=user_id, name=name, team_id=team_id, password_hash=password_hash))
        space = new_space()
        session.add(OrganizationRow(space=space, name=f"{name}'s organization"))
        session.flush()  # the account row points to both
        session.add(AccountRow(user_id=user_id, email=email, google_sub=google_sub, space=space, role=LEAD, is_admin=True))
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


def change_team(user: User, team_id: str) -> User:
    """Every team in the space belongs to this one person, who can see both sides of a request between
    teams only this way. The space itself never changes."""
    with get_session() as session:
        session.get(UserRow, user.user_id).team_id = team_id
        session.commit()
    return _user(user.user_id)


def delete_account(user: User) -> None:
    """Delete an account with its organization and everything in it, all at once or not at all.

    Only the daily counters stay. They hold no name, email or text, and are needed to keep the limits.
    """
    if not user.is_visitor:
        raise ValueError("Only self-made accounts can be deleted")
    with get_session() as session:
        email = session.scalar(select(AccountRow.email).where(AccountRow.user_id == user.user_id))
        chats = select(ConversationRow.id).where(ConversationRow.owner == user.owner)
        for table, which in (
            (MessageRow, MessageRow.conversation_id.in_(chats)),  # before their chats
            (ConversationRow, ConversationRow.owner == user.owner),
            (PreferenceRow, PreferenceRow.owner == user.owner),
            (GapRow, GapRow.space == user.space),
            (RequestRow, RequestRow.space == user.space),
            (DecisionRow, DecisionRow.space == user.space),
            (InsightRow, InsightRow.content["space"].as_string() == user.space),
            (DocumentChunkRow, DocumentChunkRow.space == user.space),
            (SignupRow, SignupRow.email == email),
            (AccountRow, AccountRow.user_id == user.user_id),
            (UserRow, UserRow.user_id == user.user_id),
            (OrganizationRow, OrganizationRow.space == user.space),
        ):
            session.execute(delete(table).where(which).execution_options(synchronize_session=False))
        session.commit()


def google_user(person: GoogleIdentity, team_id: str | None, address: str) -> User | None:
    """The person's account. A new person needs a team first: without one, the answer is None."""
    with get_session() as session:
        account = session.scalar(select(AccountRow).where(AccountRow.google_sub == person.sub))
        if account:
            return _user(account.user_id)
        account = session.scalar(select(AccountRow).where(AccountRow.email == person.email))
        if account:
            # Join the two only when Google runs the mailbox. Otherwise it may have a new owner by now.
            if not person.owns_email or account.google_sub:
                raise AccountError("This email already has an account. Please log in with your password.")
            account.google_sub = person.sub
            session.commit()
            return _user(account.user_id)
        if team_id is None:
            return None
        limit_accounts(address)
        # No password was chosen, so store the hash of a random one that nobody knows.
        return _create(session, person.name, person.email, team_id, hash_password(secrets.token_urlsafe(32)), person.sub)
