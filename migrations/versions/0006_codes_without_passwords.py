"""People log in with a code by email. Nobody chooses a password, so a waiting code needs no name and password."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM signups")  # codes live ten minutes, and the old ones belong to the old form
    with op.batch_alter_table("signups") as table:
        table.drop_column("name")
        table.drop_column("password_hash")


def downgrade() -> None:
    op.execute("DELETE FROM signups")
    with op.batch_alter_table("signups") as table:
        table.add_column(sa.Column("name", sa.String(length=100), nullable=False))
        table.add_column(sa.Column("password_hash", sa.String(length=255), nullable=False))
