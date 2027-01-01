"""Preserve existing water reservations and track cost revisions independently."""

from alembic import op

revision = "0007_cost_hours"
down_revision = "0006_billing"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE statistics_targets ADD COLUMN kind TEXT NOT NULL DEFAULT 'water'
        CHECK (kind IN ('water', 'cost'))
    """)
    op.execute("""
        CREATE TABLE cost_hours (
            target TEXT NOT NULL REFERENCES statistics_targets(target),
            start TEXT NOT NULL,
            delta_cents INTEGER NOT NULL CHECK(delta_cents >= 0),
            total_cents INTEGER NOT NULL CHECK(total_cents >= delta_cents),
            revision INTEGER NOT NULL DEFAULT 1 CHECK(revision > 0),
            verified INTEGER NOT NULL DEFAULT 0 CHECK(verified BETWEEN 0 AND revision),
            PRIMARY KEY(target, start)
        ) STRICT
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to preserve cost checkpoints")
