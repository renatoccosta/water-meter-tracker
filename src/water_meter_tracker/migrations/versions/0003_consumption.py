"""Preserve imported consumption independently from physical observations."""

from alembic import op

revision = "0003_consumption"
down_revision = "0002_statistics"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE historical_consumption (
            series TEXT NOT NULL,
            start_utc TEXT NOT NULL,
            original_start TEXT NOT NULL,
            timezone TEXT NOT NULL,
            unit TEXT NOT NULL,
            original_delta TEXT NOT NULL,
            delta_ml INTEGER NOT NULL CHECK(delta_ml >= 0),
            received TEXT NOT NULL,
            PRIMARY KEY (series, start_utc)
        )
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to preserve historical consumption")
