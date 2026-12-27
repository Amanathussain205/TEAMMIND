"""Organizations, and a role for every account.

Until now a space belonged to one account. From here it belongs to an organization, which can have many
people. Every existing account gets its own organization, as its admin and the lead of its team. Its
documents, chats and requests stay where they are, because the space keeps its ID.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# The names PostgreSQL gave to rules that were created without one. SQLite (the tests) gives none, so
# Alembic uses these there too.
NAMES = {"fk": "%(table_name)s_%(column_0_name)s_fkey", "uq": "%(table_name)s_%(column_0_name)s_key"}


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("space", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("space"),
    )
    op.execute("""
        INSERT INTO organizations (space, name, created_at)
        SELECT accounts.space, users.name || '''s organization', accounts.created_at
        FROM accounts JOIN users ON users.user_id = accounts.user_id
    """)
    # Documents first point to the organization. Only then may several accounts share one space.
    with op.batch_alter_table("document_chunks", naming_convention=NAMES) as table:
        table.drop_constraint("document_chunks_space_fkey", type_="foreignkey")
        table.create_foreign_key("document_chunks_space_fkey", "organizations", ["space"], ["space"], ondelete="CASCADE")
    with op.batch_alter_table("accounts", naming_convention=NAMES) as table:
        table.drop_constraint("accounts_space_key", type_="unique")
        table.create_index("ix_accounts_space", ["space"])
        table.create_foreign_key("accounts_space_fkey", "organizations", ["space"], ["space"], ondelete="CASCADE")
        table.add_column(sa.Column("role", sa.String(length=20), server_default="member", nullable=False))
        table.add_column(sa.Column("is_admin", sa.Boolean(), server_default=sa.false(), nullable=False))
        table.create_check_constraint("accounts_valid_role", "role IN ('member', 'lead')")
    op.execute("UPDATE accounts SET role = 'lead', is_admin = true")


def downgrade() -> None:
    """Works only while every organization has one person: the old tables cannot hold more."""
    with op.batch_alter_table("accounts", naming_convention=NAMES) as table:
        table.drop_constraint("accounts_valid_role", type_="check")
        table.drop_column("is_admin")
        table.drop_column("role")
        table.drop_constraint("accounts_space_fkey", type_="foreignkey")
        table.drop_index("ix_accounts_space")
        table.create_unique_constraint("accounts_space_key", ["space"])
    with op.batch_alter_table("document_chunks", naming_convention=NAMES) as table:
        table.drop_constraint("document_chunks_space_fkey", type_="foreignkey")
        table.create_foreign_key("document_chunks_space_fkey", "accounts", ["space"], ["space"], ondelete="CASCADE")
    op.drop_table("organizations")
