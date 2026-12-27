"""Shared team work: who added a document, who asked a question, and the change history.

Documents that already exist get their owner from the name stored in them, if exactly one person in that team
has it. The others can only be changed by the team lead.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

NAMES = {"fk": "%(table_name)s_%(column_0_name)s_fkey", "uq": "%(table_name)s_%(column_0_name)s_key"}

# A line may only disappear together with its whole organization.
APPEND_ONLY = """
CREATE FUNCTION audit_log_is_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' AND NOT EXISTS (SELECT 1 FROM organizations WHERE space = OLD.space) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'The change history cannot be changed';
END $$
"""


def upgrade() -> None:
    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("space", sa.String(length=40), nullable=False),
        sa.Column("team_id", sa.String(length=20), nullable=True),
        sa.Column("actor", sa.String(length=100), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["space"], ["organizations.space"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_log_space", "audit_log", ["space"])
    with op.batch_alter_table("document_chunks", naming_convention=NAMES) as table:
        table.add_column(sa.Column("added_by", sa.String(length=50), nullable=True))
        table.create_foreign_key("document_chunks_added_by_fkey", "users", ["added_by"], ["user_id"], ondelete="SET NULL")
    op.add_column("team_requests", sa.Column("asked_by_id", sa.String(length=50), nullable=True))

    chunks = sa.table("document_chunks", sa.column("space"), sa.column("team_id"), sa.column("details", sa.JSON),
                      sa.column("source"), sa.column("added_by"))
    connection = op.get_bind()
    people = connection.execute(sa.text(
        "SELECT a.space, u.team_id, u.name, u.user_id FROM accounts a JOIN users u ON u.user_id = a.user_id")).all()
    names: dict[tuple, list[str]] = {}
    for space, team_id, name, user_id in people:
        names.setdefault((space, team_id, name), []).append(user_id)
    writers = {(r.space, r.team_id, r.source): (r.details or {}).get("writer") for r in connection.execute(sa.select(
        chunks.c.space, chunks.c.team_id, chunks.c.source, chunks.c.details))}
    for (space, team_id, source), writer in writers.items():
        found = names.get((space, team_id, writer), [])
        if len(found) == 1:
            connection.execute(chunks.update().where(chunks.c.space == space, chunks.c.team_id == team_id,
                                                     chunks.c.source == source).values(added_by=found[0]))

    if connection.dialect.name == "postgresql":
        op.execute(APPEND_ONLY)
        op.execute("CREATE TRIGGER audit_log_append_only BEFORE UPDATE OR DELETE ON audit_log "
                   "FOR EACH ROW EXECUTE FUNCTION audit_log_is_append_only()")


def downgrade() -> None:
    op.drop_column("team_requests", "asked_by_id")
    with op.batch_alter_table("document_chunks", naming_convention=NAMES) as table:
        table.drop_constraint("document_chunks_added_by_fkey", type_="foreignkey")
        table.drop_column("added_by")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER audit_log_append_only ON audit_log")
        op.execute("DROP FUNCTION audit_log_is_append_only()")
    op.drop_index("ix_audit_log_space", "audit_log")
    op.drop_table("audit_log")
