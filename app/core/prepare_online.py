"""Prepare the public site's database once, from this computer, before the site is opened.

    python -m app.core.prepare_online

Reads the online database's address from `.env.online` (copy deploy/online.env.example), never from
`.env`, so it can't touch the local database by mistake. It creates the tables and demo users, saves
the approved profiles, and prepares Compare, Then and now, and Conflicts (up to 15 paid AI calls the
first time, a few cents). Safe to repeat: whatever is already there is kept.

The website itself does none of this, so it starts faster each time the host wakes it up.
"""

import shutil
import tempfile
from pathlib import Path

from dotenv import dotenv_values

from app.core.config import settings
from app.ingestion.indexer import PACKED_INDEX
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


def use_online(values: dict[str, str], index: Path) -> None:
    """Point this one run at the online database and at a copy of the packed index.

    The local index is never used here: it may hold uploaded files, which must not reach the public site.
    """
    settings.db_host, settings.db_port = values["DB_HOST"], int(values["DB_PORT"])
    settings.db_name, settings.db_user = values["DB_NAME"], values["DB_USER"]
    settings.db_password, settings.db_sslmode = values["DB_PASSWORD"], "require"
    settings.chroma_dir = str(index)


def main() -> None:
    values = read_online()
    if not PACKED_INDEX.is_dir():
        raise SystemExit("deploy/index is missing. Run: python -m app.ingestion.indexer --pack")
    # Imported late, so nothing opens a connection before the settings point to the online database.
    from app.core.seed import seed
    from app.profiles.approve import approve_profiles
    from app.rag.insights import PRESETS, prepare

    # Opening an index changes its files, so work on a copy and keep the packed one as committed.
    folder = Path(tempfile.mkdtemp(prefix="teammind_"))
    try:
        shutil.copytree(PACKED_INDEX, folder / "index")
        use_online(values, folder / "index")
        print(f"Tables ready. Demo users added: {seed()}")
        print(f"Profiles saved: {', '.join(approve_profiles(list(PRESETS)))}")
        for team in PRESETS:
            print(f"{team}: prepared {', '.join(prepare(team)) or 'nothing, all saved already'}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)  # Windows may still hold a file; it is only a temporary copy
    print("The online database is ready.")


if __name__ == "__main__":
    main()
