"""Bring a database's tables up to date with Alembic. Safe to repeat.

`create_all` can only create a table that is missing. Changing one that already holds people's data takes a
migration: a small numbered script in migrations/versions. Alembic writes the number of the last one it ran
in the table `alembic_version`, so each script runs once per database, in order.
"""

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

from app.ingestion.loaders import REPO_ROOT


def upgrade_database(engine: Engine, revision: str = "head") -> None:
    """Run every migration this database has not seen yet: all of them, or none if one fails."""
    config = Config(REPO_ROOT / "alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
