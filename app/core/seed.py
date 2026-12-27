"""Create or update the database tables, and add the demo users.

    python -m app.core.seed                         do what is missing (safe to repeat)
    python -m app.core.seed --set-password ayesha   give one user their own password
"""

from app.core.auth import User, hash_password
from app.core.config import settings
from app.core.database import LEAD, UserRow, get_engine, get_session
from app.core.migrate import upgrade_database

# Two demo users per team, named after people in the corpus. They start with DEMO_PASSWORD.
DEMO_USERS = [
    User(user_id="bilal", name="Bilal Qureshi", team_id="dev", role=LEAD),
    User(user_id="hira", name="Hira Javed", team_id="dev"),
    User(user_id="ayesha", name="Ayesha Malik", team_id="sales", role=LEAD),
    User(user_id="kamran", name="Kamran Shah", team_id="sales"),
    User(user_id="zara", name="Zara Ahmed", team_id="social", role=LEAD),
    User(user_id="noor", name="Noor Fatima", team_id="social"),
]


def seed() -> int:
    """Bring the tables up to date and add missing demo users; existing users are left as they are. Returns how many were added."""
    upgrade_database(get_engine())
    added = 0
    with get_session() as session:
        for user in DEMO_USERS:
            if session.get(UserRow, user.user_id) is None:
                session.add(UserRow(user_id=user.user_id, name=user.name, team_id=user.team_id, password_hash=hash_password(settings.demo_password)))
                added += 1
        session.commit()
    return added


def set_password(user_id: str, password: str) -> None:
    with get_session() as session:
        row = session.get(UserRow, user_id)
        if row is None:
            raise ValueError(f"Unknown user '{user_id}'")
        row.password_hash = hash_password(password)
        session.commit()


if __name__ == "__main__":
    import argparse
    from getpass import getpass

    parser = argparse.ArgumentParser(description="Set up the TeamMind database.")
    parser.add_argument("--set-password", metavar="USER", help="change one user's password (asks for it)")
    args = parser.parse_args()

    if args.set_password:
        new_password = getpass("New password: ")
        if not new_password or new_password != getpass("Repeat it: "):
            raise SystemExit("The passwords are empty or do not match; nothing was changed.")
        set_password(args.set_password, new_password)
        print(f"Password changed for {args.set_password}")
    else:
        print(f"Database '{settings.db_name}' is ready. Demo users added: {seed()}")
