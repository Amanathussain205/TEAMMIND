"""The people of one organization: invite, move, change a role, remove, leave.

Every change checks its rule here on the server, inside one database transaction that first locks the
organization. Two admins who click at the same moment therefore cannot leave it without an admin, or give one
team two leads. A person's team and role are read from the database on every request, so a change works at once.
"""

import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.accounts import TEAM_NAMES, lead_of
from app.core.audit import record
from app.core.auth import User, find_user
from app.core.database import (LEAD, AccountRow, AuditRow, ConversationRow, DecisionRow, DocumentChunkRow, GapRow, InsightRow, InvitationRow,
                               MessageRow, OrganizationRow, PreferenceRow, RequestRow, SignupRow, TeamProfileRow, UserRow,
                               get_session)
from app.core.invitation_email import write_invitation
from app.core.limits import LimitReached, limit_invitations
from app.core.mail import MailError, mail_connected, send_mail

log = logging.getLogger(__name__)
INVITATION_DAYS = 14
MAX_PEOPLE = 30  # with open invitations


class PeopleError(Exception):
    """A rule was broken. The message is safe to show to the user."""


class NotAdmin(Exception):
    """Only an admin may do this."""


class NotFound(Exception):
    """No such person or invitation in this organization."""


def _lock(session: Session, user: User, admin: bool = True) -> AccountRow:
    """Lock the organization and read the caller's own row again: the role may have changed a moment ago."""
    session.get(OrganizationRow, user.space, with_for_update=True)
    me = session.get(AccountRow, user.user_id, populate_existing=True)
    if me is None or me.space != user.space or (admin and not me.is_admin):
        raise NotAdmin
    return me


def _person(session: Session, user: User, user_id: str) -> tuple[AccountRow, UserRow]:
    """Someone of the caller's own organization. A person of another one is as unknown as a wrong ID."""
    account = session.get(AccountRow, user_id)
    if account is None or account.space != user.space:
        raise NotFound
    return account, session.get(UserRow, user_id)


def _need_free_lead(session: Session, space: str, team_id: str, besides: str = "") -> None:
    lead = lead_of(session, space, team_id)
    if lead and lead.user_id != besides:
        raise PeopleError(f"{TEAM_NAMES[team_id]} already has a team lead: {lead.name}. Make them a member first.")


def _need_other_admin(session: Session, account: AccountRow) -> None:
    others = session.scalar(select(func.count()).select_from(AccountRow).where(
        AccountRow.space == account.space, AccountRow.is_admin, AccountRow.user_id != account.user_id))
    if account.is_admin and not others:
        raise PeopleError("An organization needs an admin. Make someone else admin first.")


def _role(role: str) -> str:
    return "team lead" if role == LEAD else "a member"


def overview(user: User) -> dict:
    """Everyone in the organization. Only an admin sees who is invited."""
    with get_session() as session:
        rows = session.execute(select(AccountRow, UserRow).join(UserRow, UserRow.user_id == AccountRow.user_id)
                               .where(AccountRow.space == user.space).order_by(func.lower(UserRow.name), UserRow.user_id)).all()
        invited = session.scalars(select(InvitationRow).where(
            InvitationRow.space == user.space, InvitationRow.expires_at > datetime.now(timezone.utc))
            .order_by(InvitationRow.email)).all() if user.is_admin else []
        return {
            "organization": user.organization,
            "people": [{"user_id": a.user_id, "name": u.name, "email": a.email, "team_id": u.team_id, "role": a.role,
                        "is_admin": a.is_admin} for a, u in rows],
            "invitations": [{"id": i.id, "email": i.email, "team_id": i.team_id, "role": i.role,
                             "expires_on": i.expires_at.date().isoformat()} for i in invited],
        }


def rename(user: User, name: str) -> None:
    with get_session() as session:
        _lock(session, user)
        session.get(OrganizationRow, user.space).name = name
        record(session, user, f"renamed the organization to {name}")
        session.commit()


def invite(user: User, email: str, team_id: str, role: str, address: str) -> bool:
    """Keep a place for this email and tell the person. A second invitation replaces the first.

    Returns whether the email went out. The place counts either way, so a mail problem never loses an invitation.
    The admin is not told when the email already has an account in another organization: that is private.
    """
    with get_session() as session:
        _lock(session, user)
        now = datetime.now(timezone.utc)
        session.execute(delete(InvitationRow).where(InvitationRow.space == user.space,
                                                    (InvitationRow.email == email) | (InvitationRow.expires_at < now)))
        if session.scalar(select(AccountRow.user_id).where(AccountRow.space == user.space, AccountRow.email == email)):
            raise PeopleError("This person is already in your organization. You can change their team in the list below.")
        people, waiting = (session.scalar(select(func.count()).select_from(table).where(table.space == user.space))
                           for table in (AccountRow, InvitationRow))
        if people + waiting >= MAX_PEOPLE:
            raise PeopleError(f"An organization can have {MAX_PEOPLE} people, with open invitations")
        if role == LEAD:
            _need_free_lead(session, user.space, team_id)
            other = session.scalar(select(InvitationRow.email).where(
                InvitationRow.space == user.space, InvitationRow.team_id == team_id, InvitationRow.role == LEAD))
            if other:
                raise PeopleError(f"{other} is already invited as the lead of {TEAM_NAMES[team_id]}")
        session.add(InvitationRow(id=secrets.token_urlsafe(24), space=user.space, email=email, team_id=team_id, role=role,
                                  invited_by=user.name, expires_at=now + timedelta(days=INVITATION_DAYS)))
        # Everyone reads this line, so it does not name the invited address.
        record(session, user, f"invited someone to {TEAM_NAMES[team_id]} as {_role(role)}")
        organization = session.get(OrganizationRow, user.space).name
        has_account = session.scalar(select(AccountRow.user_id).where(AccountRow.email == email)) is not None
        session.commit()
    # After the commit: a slow mail server must not hold the lock on the organization.
    message = write_invitation(email=email, invited_by=user.name, organization=organization, team=TEAM_NAMES[team_id],
                               role="the team lead" if role == LEAD else "a member", until=(now + timedelta(days=INVITATION_DAYS)).date(),
                               has_account=has_account)
    try:
        limit_invitations(address, user.space, email)
        send_mail(email, message.subject, message.text, message.html)
    except (LimitReached, MailError) as error:
        log.warning("Invitation not emailed: %s", error)
        return False
    return mail_connected()  # on a developer's PC the email is only shown in the terminal


def unusable_invitations(user: User) -> list[dict]:
    """Invitations of other organizations that this person cannot use, because their email already has this account.

    Someone who came with a Google address that Google does not run may not own the mailbox any more, so they learn
    nothing here (as in `invitations_for`).
    """
    with get_session() as session:
        account = session.get(AccountRow, user.user_id)
        if account is None or (account.google_sub and not account.email.endswith("@gmail.com")):
            return []
        rows = session.execute(
            select(InvitationRow, OrganizationRow.name).join(OrganizationRow, OrganizationRow.space == InvitationRow.space)
            .where(InvitationRow.email == account.email, InvitationRow.space != account.space,
                   InvitationRow.expires_at > datetime.now(timezone.utc))
            .order_by(InvitationRow.expires_at.desc())).all()
        return [{"id": row.id, "organization": name, "invited_by": row.invited_by, "team_id": row.team_id} for row, name in rows]


def cancel_invitation(user: User, invitation_id: str) -> None:
    with get_session() as session:
        _lock(session, user)
        row = session.get(InvitationRow, invitation_id)
        if row is None or row.space != user.space:
            raise NotFound
        session.delete(row)
        record(session, user, f"cancelled an invitation to {TEAM_NAMES[row.team_id]}")
        session.commit()


def change_person(user: User, user_id: str, team_id: str, role: str, is_admin: bool) -> User:
    """Set someone's team and role. After a move their old login stops working, because its team no longer matches."""
    with get_session() as session:
        _lock(session, user)
        account, person = _person(session, user, user_id)
        if not is_admin:
            _need_other_admin(session, account)
        if role == LEAD:
            _need_free_lead(session, user.space, team_id, besides=user_id)
        changes = [f"moved {person.name} from {TEAM_NAMES[person.team_id]} to {TEAM_NAMES[team_id]}"] if person.team_id != team_id else []
        if account.role != role:
            changes.append(f"made {person.name} {_role(role)}")
        if account.is_admin != is_admin:
            changes.append(f"made {person.name} an admin" if is_admin else f"removed {person.name} as admin")
        for change in changes:
            record(session, user, change)
        person.team_id, account.role, account.is_admin = team_id, role, is_admin
        session.commit()
    return find_user(user_id)[0]


def remove_person(user: User, user_id: str) -> None:
    """Delete someone's login, chats and settings. Documents they added stay with the team."""
    with get_session() as session:
        _lock(session, user)
        account, person = _person(session, user, user_id)
        _need_other_admin(session, account)
        record(session, user, f"removed {person.name}")
        _delete_people(session, [account])
        session.commit()


def delete_account(user: User) -> None:
    """Leave, and delete one's own account. The last person takes the organization with them."""
    with get_session() as session:
        account = _lock(session, user, admin=False)
        everyone = session.scalars(select(AccountRow).where(AccountRow.space == user.space)).all()
        if len(everyone) == 1:
            _delete_organization(session, user.space, everyone)
        else:
            _need_other_admin(session, account)
            record(session, user, "left and deleted their account")
            _delete_people(session, [account])
        session.commit()


def delete_organization(user: User) -> None:
    """Everyone's account and everything they stored, all at once or not at all."""
    with get_session() as session:
        _lock(session, user)
        _delete_organization(session, user.space, session.scalars(select(AccountRow).where(AccountRow.space == user.space)).all())
        session.commit()


def _delete_people(session: Session, accounts: list[AccountRow]) -> None:
    """Only the daily counters stay. They hold no name, email or text, and are needed to keep the limits."""
    ids, owners = [a.user_id for a in accounts], [f"{a.space}:{a.user_id}" for a in accounts]  # as User.owner
    chats = select(ConversationRow.id).where(ConversationRow.owner.in_(owners))
    _delete(session, (
        (MessageRow, MessageRow.conversation_id.in_(chats)),  # before their chats
        (ConversationRow, ConversationRow.owner.in_(owners)),
        (PreferenceRow, PreferenceRow.owner.in_(owners)),
        (SignupRow, SignupRow.email.in_([a.email for a in accounts])),
        (AccountRow, AccountRow.user_id.in_(ids)),
        (UserRow, UserRow.user_id.in_(ids)),
    ))


def _delete_organization(session: Session, space: str, everyone: list[AccountRow]) -> None:
    _delete_people(session, everyone)
    _delete(session, (
        *((table, table.space == space) for table in (GapRow, RequestRow, DecisionRow, DocumentChunkRow, InvitationRow, TeamProfileRow)),
        (InsightRow, InsightRow.content["space"].as_string() == space),
        (OrganizationRow, OrganizationRow.space == space),
        (AuditRow, AuditRow.space == space),  # PostgreSQL has removed them with the organization, and only then allows it
    ))


def _delete(session: Session, parts) -> None:
    for table, which in parts:
        session.execute(delete(table).where(which).execution_options(synchronize_session=False))
