"""Bind a verified archive to a physical baseline."""

from alembic import op

revision = "0004_handoff"
down_revision = "0003_consumption"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE handoffs (
            series TEXT PRIMARY KEY,
            unit TEXT NOT NULL,
            channel TEXT NOT NULL,
            anchor INTEGER NOT NULL UNIQUE REFERENCES revisions(id),
            UNIQUE(unit, channel)
        )
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to preserve the historical handoff")
