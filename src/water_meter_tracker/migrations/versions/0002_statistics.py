"""Remember attempted hours, including writes with an unknown outcome."""

from alembic import op

revision = "0002_statistics"
down_revision = "0001_core"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE statistics_targets (
            target TEXT PRIMARY KEY,
            unit TEXT NOT NULL,
            channel TEXT NOT NULL
        )
    """)
    op.execute("""
        CREATE TABLE statistics_hours (
            target TEXT NOT NULL REFERENCES statistics_targets(target),
            start TEXT NOT NULL,
            PRIMARY KEY (target, start)
        )
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to preserve synchronization history")
