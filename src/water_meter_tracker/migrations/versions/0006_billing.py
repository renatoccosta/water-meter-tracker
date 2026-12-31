"""Versioned BRL tariffs, measurement cycles and individual cost evidence."""

from alembic import op

revision = "0006_billing"
down_revision = "0005_diagnostics"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE tariffs (
            id INTEGER PRIMARY KEY,
            unit TEXT NOT NULL, channel TEXT NOT NULL,
            effective TEXT NOT NULL, name TEXT NOT NULL,
            fixed_cents INTEGER NOT NULL CHECK (fixed_cents >= 0),
            UNIQUE(unit, channel, effective)
        ) STRICT
    """)
    op.execute("""
        CREATE TABLE tariff_tiers (
            tariff_id INTEGER NOT NULL REFERENCES tariffs(id),
            position INTEGER NOT NULL, upper_m3 TEXT, rate_brl TEXT NOT NULL,
            PRIMARY KEY(tariff_id, position)
        ) STRICT
    """)
    op.execute("""
        CREATE TABLE billing_cycles (
            id INTEGER PRIMARY KEY,
            unit TEXT NOT NULL, channel TEXT NOT NULL,
            start TEXT NOT NULL, end TEXT NOT NULL CHECK (end > start),
            UNIQUE(unit, channel, start), UNIQUE(unit, channel, id)
        ) STRICT
    """)
    op.execute("""
        CREATE TABLE charges (
            id INTEGER PRIMARY KEY,
            unit TEXT NOT NULL, channel TEXT NOT NULL,
            source TEXT NOT NULL CHECK(source IN ('estimate','provider','invoice')),
            reference TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision > 0),
            amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
            cycle_id INTEGER, competence TEXT, due TEXT,
            average INTEGER NOT NULL CHECK(average IN (0,1)),
            recorded TEXT NOT NULL,
            FOREIGN KEY(unit,channel,cycle_id) REFERENCES billing_cycles(unit,channel,id),
            UNIQUE(unit,channel,source,reference,revision)
        ) STRICT
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a compatible backup")
