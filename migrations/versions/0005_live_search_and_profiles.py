"""A version number for each organization's documents, and team profiles with their versions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("organizations", sa.Column("documents_version", sa.Integer(), server_default="0", nullable=False))
    op.create_table(
        "team_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("space", sa.String(length=40), nullable=False),
        sa.Column("team_id", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("content", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        sa.Column("created_by", sa.String(length=100), nullable=False),
        sa.Column("approved_by", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("team_id IN ('dev', 'sales', 'social')", name="team_profiles_valid_team"),
        sa.CheckConstraint("status IN ('draft', 'approved', 'replaced')", name="team_profiles_valid_status"),
        sa.ForeignKeyConstraint(["space"], ["organizations.space"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space", "team_id", "version"),
    )


def downgrade() -> None:
    op.drop_table("team_profiles")
    op.drop_column("organizations", "documents_version")
