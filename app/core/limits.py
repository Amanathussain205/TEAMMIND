"""Daily limits for the public site, so visitors cannot spend the API budget.

Four counters per day: the person, their organization, their network address and the whole site. An
expensive action counts for more than one question. The demo people on a developer's PC are not limited.
"""

import hashlib
from datetime import date, datetime

from sqlalchemy.exc import IntegrityError

from app.core.auth import User
from app.core.config import settings
from app.core.database import UsageRow, get_session


class LimitReached(Exception):
    """The message is safe to show to the user."""


def _add(key: str, cost: int, limit: int, message: str) -> None:
    """Count `cost` calls, or raise and count nothing."""
    _add_all([(key, limit, message)], cost)


def _add_all(counters: list[tuple[str, int, str]], cost: int) -> None:
    """Count `cost` in every counter, or raise and count nothing at all. Rows are locked while they are checked."""
    for _ in range(3):  # another try if a request at the same moment created one of today's rows
        with get_session() as session:
            for key, limit, message in counters:
                row = session.get(UsageRow, (date.today(), key), with_for_update=True)
                used = row.calls if row else 0
                if used + cost > limit:
                    left = limit - used
                    raise LimitReached(f"This counts as {cost} questions, but only {left} {'is' if left == 1 else 'are'} left today. "
                                       "You can still ask single questions." if cost > 1 and left > 0 else message)
                if row:
                    row.calls += cost
                else:
                    session.add(UsageRow(day=date.today(), key=key, calls=cost))
            try:
                session.commit()
                return
            except IntegrityError:
                session.rollback()
    raise LimitReached("The site is busy. Please try again.")


def _private(kind: str, value: str) -> str:
    """A counter name that does not reveal the email or address it counts."""
    return f"{kind}:{hashlib.sha256(value.encode()).hexdigest()[:32]}"


def limit_emails(address: str, email: str) -> None:
    """Before a code is emailed, so the site cannot be used to flood someone's mailbox. The limit per person and
    network is the lower one, so a stranger cannot easily use up someone else's codes for the day."""
    later = "Too many codes were requested. Please try again tomorrow, or continue with Google."
    _add(_private("mail-to-from", f"{address} {email}"), 1, 10, later)
    _add(_private("mail-to", email), 1, 20, later)
    _add(_private("mail-from", address), 1, 60, later)
    _add("mail-site", 1, 400, later)  # Gmail itself stops at about 500 a day


def limit_lookups(address: str, told: bool) -> None:
    """The two doors say whether an email has an account. So nobody can check a long list of addresses: call with
    told=False before looking one up, for every address alike, and with told=True when the page is about to tell."""
    key = _private(f"lookup{datetime.now().hour}", address)
    _add(key, int(told), 10_000 if told else 19, "Too many tries. Please try again in an hour, or continue with Google.")


def limit_invitations(address: str, space: str, email: str) -> None:
    """Before an invitation is emailed. Anyone can create an organization, so without this an admin could use TeamMind
    to send emails to strangers. Invitations also leave most of the day's emails for the login codes."""
    message = "No more invitations can be emailed today."
    _add_all([
        (_private("invite-to", email), 3, message),
        (f"invite-space:{space}", 30, message),
        (_private("invite-from", address), 40, message),
        ("invite-site", 100, message),
        ("mail-site", 400, message),
    ], 1)


def limit_accounts(address: str) -> None:
    _add(_private("accounts", address), 1, 20, "Too many new accounts from your network today.")


def login_failures(address: str, username: str, failed: bool) -> None:
    """Call with failed=False before checking a password (stops after too many wrong ones this hour),
    and with failed=True after a wrong one. Counted per person and network, so nobody can easily
    lock someone else out. The last counter stops guessing from many networks at once; Google and a new password still work."""
    hour = datetime.now().hour
    for key, limit in ((_private(f"login{hour}", f"{address} {username}"), 10), (_private(f"login{hour}", address), 50),
                       (_private(f"login-all{hour}", username), 100)):
        if failed:
            _add(key, 1, 10_000, "")
        else:
            _add(key, 0, limit - 1, "Too many wrong passwords. Please try again in an hour.")


def spend(user: User, address: str, cost: int = 1) -> None:
    """Call before every paid action."""
    if not user.is_visitor:
        return
    tomorrow = "Please come back tomorrow."
    _add_all([
        (f"person:{user.user_id}", settings.limit_person, f"You have used today's questions. {tomorrow}"),
        (f"space:{user.space}", settings.limit_space, f"Your organization has used today's questions. {tomorrow}"),
        (f"address:{address}", settings.limit_address, f"Your network has used today's questions. {tomorrow}"),
        ("site", settings.limit_site, f"TeamMind has reached its limit for today. {tomorrow}"),
    ], cost)
