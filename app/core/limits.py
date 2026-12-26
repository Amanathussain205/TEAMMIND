"""Daily limits for the public demo, so visitors cannot spend the API budget.

Three counters per day: the visitor's space, their network address and the whole site. An
expensive action counts for more than one question. Normal accounts are not limited.
"""

from datetime import date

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


def spend(user: User, address: str, cost: int = 1) -> None:
    """Call before every paid action."""
    if not user.is_visitor:
        return
    tomorrow = "Please come back tomorrow."
    _add(f"space:{user.space}", cost, settings.limit_space, f"You have used today's questions for this demo. {tomorrow}")
    _add(f"address:{address}", cost, settings.limit_address, f"Your network has used today's questions. {tomorrow}")
    _add("site", cost, settings.limit_site, f"The demo has reached its limit for today. {tomorrow}")
