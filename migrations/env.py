"""How Alembic reaches the database. It runs for every `alembic ...` command and for app/core/migrate.py."""

from alembic import context

from app.core.database import Base, get_engine


def run(connection) -> None:
    # Comparing with Base.metadata lets `alembic revision --autogenerate` and `alembic check` find differences.
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


if given := context.config.attributes.get("connection"):
    run(given)
else:
    with get_engine().connect() as connection:
        run(connection)
