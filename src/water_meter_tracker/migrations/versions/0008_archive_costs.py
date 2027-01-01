"""Bind reviewed billing cycles to archived deltas without changing physical data."""

from alembic import op

revision = "0008_archive_costs"
down_revision = "0007_cost_hours"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE archive_costs (
            cycle_id INTEGER PRIMARY KEY REFERENCES billing_cycles(id),
            series TEXT NOT NULL REFERENCES handoffs(series),
            start_utc TEXT NOT NULL,
            allocated_ml INTEGER NOT NULL CHECK(allocated_ml > 0),
            cost_hour TEXT NOT NULL,
            estimated INTEGER NOT NULL CHECK(estimated IN (0,1)),
            closing_m3 TEXT,
            CHECK ((estimated=1 AND closing_m3 IS NOT NULL) OR
                   (estimated=0 AND closing_m3 IS NULL AND cost_hour=start_utc)),
            UNIQUE(series,start_utc),
            FOREIGN KEY(series,start_utc) REFERENCES historical_consumption(series,start_utc)
        ) STRICT
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to preserve reviewed archive links")
