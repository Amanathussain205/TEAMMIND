"""Daily limits for the public site, so visitors cannot spend the API budget.

Three counters per day: the visitor's space, their network address and the whole site. An
expensive action counts for more than one question. Normal accounts are not limited.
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
    """Count `cost` calls, or raise and count nothing. The row is locked while it is checked."""
    for _ in range(2):  # a second try if another request created today's row at the same moment
        with get_session() as session:
            row = session.get(UsageRow, (date.today(), key), with_for_update=True)
            if (row.calls if row else 0) + cost > limit:
                raise LimitReached(message)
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
    """Before a sign-up email, so the site cannot be used to flood someone's mailbox."""
    later = "Too many codes were requested. Please try again tomorrow."
    _add(_private("mail-to", email), 1, 5, later)
    _add(_private("mail-from", address), 1, 20, later)
    _add("mail-site", 1, 200, later)


def limit_accounts(address: str) -> None:
    _add(_private("accounts", address), 1, 20, "Too many new accounts from your network today.")


def login_failures(address: str, username: str, failed: bool) -> None:
    """Call with failed=False before checking a password (stops after too many wrong ones this hour),
    and with failed=True after a wrong one. Counted per person and address, so nobody can lock
    someone else out from another network."""
    hour = datetime.now().hour
    for key, limit in ((_private(f"login{hour}", f"{address} {username}"), 10), (_private(f"login{hour}", address), 50)):
        if failed:
            _add(key, 1, 10_000, "")
        else:
            _add(key, 0, limit - 1, "Too many wrong passwords. Please try again in an hour.")


def spend(user: User, address: str, cost: int = 1) -> None:
    """Call before every paid action."""
    if not user.is_visitor:
        return
    tomorrow = "Please come back tomorrow."
    _add(f"space:{user.space}", cost, settings.limit_space, f"You have used today's questions. {tomorrow}")
    _add(f"address:{address}", cost, settings.limit_address, f"Your network has used today's questions. {tomorrow}")
    _add("site", cost, settings.limit_site, f"TeamMind has reached its limit for today. {tomorrow}")
