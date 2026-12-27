"""Invitations, and sign-ups without a team.

A person's team no longer comes from the sign-up form. The admin chooses it in an invitation, or the person
picks one while creating an organization, after the email is proven.
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

VALID_TEAM = "team_id IN ('dev', 'sales', 'social')"


def upgrade() -> None:
    op.create_table(
        "invitations",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("space", sa.String(length=40), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("team_id", sa.String(length=20), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("invited_by", sa.String(length=100), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(VALID_TEAM, name="invitations_valid_team"),
        sa.CheckConstraint("role IN ('member', 'lead')", name="invitations_valid_role"),
        sa.ForeignKeyConstraint(["space"], ["organizations.space"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space", "email"),
    )
    op.create_index("ix_invitations_email", "invitations", ["email"])
    op.execute("DELETE FROM signups")  # they live ten minutes, and the old ones do not fit the new flow
    with op.batch_alter_table("signups") as table:
        table.drop_constraint("signups_valid_team", type_="check")
        table.drop_column("team_id")
        table.add_column(sa.Column("verified", sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.execute("DELETE FROM signups")
    with op.batch_alter_table("signups") as table:
        table.drop_column("verified")
        table.add_column(sa.Column("team_id", sa.String(length=20), nullable=False))
        table.create_check_constraint("signups_valid_team", VALID_TEAM)
    op.drop_index("ix_invitations_email", "invitations")
    op.drop_table("invitations")
