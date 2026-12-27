"""Prepare the public site's database from this computer: create or update its tables, and remove the demo company.

    python -m app.core.prepare_online

Reads the online database's address from `.env.online` (copy deploy/online.env.example), never from
`.env`, so it can't touch the local database by mistake. Accounts people created, and everything in
their private spaces, are kept. It shows what it will delete and asks first. Free and safe to repeat.

Run it again after a change that adds a migration, before the push that needs it.
"""

from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import ColumnElement, delete, func, select

from app.core.config import settings
from app.core.database import (AccountRow, Base, ConversationRow, DecisionRow, GapRow, InsightRow, MessageRow,
                               PreferenceRow, ProfileRow, RequestRow, UserRow, get_engine, get_session)
from app.core.migrate import upgrade_database
from app.ingestion.loaders import REPO_ROOT

ONLINE_FILE = REPO_ROOT / ".env.online"
DB_KEYS = ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")


def read_online(path: Path = ONLINE_FILE) -> dict[str, str]:
    """The online database's settings. Stops if one is missing or if it is the local database."""
    if not path.is_file():
        raise SystemExit(f"{path.name} is missing. Copy deploy/online.env.example to {path.name} and fill it in.")
    values = {key: (dotenv_values(path).get(key) or "").strip() for key in DB_KEYS}
    if missing := [key for key, value in values.items() if not value]:
        raise SystemExit(f"{path.name} has no value for: {', '.join(missing)}")
    if values["DB_HOST"] in ("localhost", "127.0.0.1", "::1"):
        raise SystemExit(f"DB_HOST in {path.name} is this computer. It must be the online database.")
    return values


def use_online(values: dict[str, str]) -> None:
    """Point this one run at the online database."""
    settings.db_host, settings.db_port = values["DB_HOST"], int(values["DB_PORT"])
    settings.db_name, settings.db_user = values["DB_NAME"], values["DB_USER"]
    settings.db_password, settings.db_sslmode = values["DB_PASSWORD"], "require"


def _demo_rows(session) -> dict[str, tuple[type[Base], ColumnElement[bool]]]:
    """What belongs to the demo company: every person without an account, and every space without one."""
    spaces = select(AccountRow.space)
    owners = select(AccountRow.space + ":" + AccountRow.user_id)
    chats = select(ConversationRow.id).where(ConversationRow.owner.not_in(owners))
    people = UserRow.user_id.not_in(select(AccountRow.user_id))
    # A saved analysis does not say whose it is. Before the clean-up they are all the demo company's.
    # Afterwards they belong to accounts, and nothing is left that tells this script to touch them.
    old = session.scalar(select(func.count()).select_from(UserRow).where(people)) > 0
    return {
        "messages": (MessageRow, MessageRow.conversation_id.in_(chats)),  # before their chats
        "chats": (ConversationRow, ConversationRow.owner.not_in(owners)),
        "preferences": (PreferenceRow, PreferenceRow.owner.not_in(owners)),
        "gaps": (GapRow, GapRow.space.not_in(spaces)),
        "requests": (RequestRow, RequestRow.space.not_in(spaces)),
        "decisions": (DecisionRow, DecisionRow.space.not_in(spaces)),
        "team profiles": (ProfileRow, ProfileRow.team_id.is_not(None)),
        **({"saved analyses": (InsightRow, InsightRow.key.is_not(None))} if old else {}),
        "demo people": (UserRow, people),
    }


def remove_demo_company(confirm=input) -> bool:
    """Delete it all in one step, after a yes. Returns True when nothing of it is left."""
    with get_session() as session:
        rows = _demo_rows(session)
        counts = {name: session.scalar(select(func.count()).select_from(table).where(which))
                  for name, (table, which) in rows.items()}
        if not any(counts.values()):
            print("Nothing of the demo company is in this database.")
            return True
        print("This belongs to the demo company and will be deleted for good:")
        for name, count in counts.items():
            if count:
                print(f"  {count:>4} {name}")
        print(f"Accounts that stay: {session.scalar(select(func.count()).select_from(AccountRow))}")
        if confirm("Type yes to delete: ").strip().lower() != "yes":
            print("Nothing was deleted.")
            return False
        for table, which in rows.values():
            session.execute(delete(table).where(which).execution_options(synchronize_session=False))
        session.commit()
    print("Deleted.")
    return True


def main() -> None:
    use_online(read_online())
    upgrade_database(get_engine())
    print("Tables are up to date.")
    if remove_demo_company():
        print("The online database is ready.")


if __name__ == "__main__":
    main()
