"""The change history (audit log): who did what, and when.

    record(session, user, "added the document Prices", team=True)

The line is written in the same database transaction as the change itself, so there is never a change without
its line, or a line without its change. Changes to people are visible to the whole organization. A team's
work is visible only to that team, because even a document's title can be a secret.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import User
from app.core.database import AuditRow, as_utc, get_session

PAGE = 30


def record(session: Session, user: User, action: str, team: bool | str = False) -> None:
    """Add one line; the caller commits. `team` is True for the person's own team, or the ID of another one."""
    if user.is_visitor:  # the demo company on a developer's PC has no organization and no history
        team_id = user.team_id if team is True else team or None
        session.add(AuditRow(space=user.space, team_id=team_id, actor=user.name, action=action[:1000]))


def history(user: User, before: int | None = None) -> list[dict]:
    """The newest lines this person may read. `before` is the last ID already shown."""
    with get_session() as session:
        lines = select(AuditRow).where(AuditRow.space == user.space,
                                       AuditRow.team_id.is_(None) | (AuditRow.team_id == user.team_id))
        if before is not None:
            lines = lines.where(AuditRow.id < before)
        rows = session.scalars(lines.order_by(AuditRow.id.desc()).limit(PAGE))
        return [{"id": r.id, "at": as_utc(r.at).isoformat(), "who": r.actor, "what": r.action, "team_only": r.team_id is not None}
                for r in rows]
