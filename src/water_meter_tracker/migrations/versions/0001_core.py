"""Installations and append-only reading revisions."""

from alembic import op

revision = "0001_core"
down_revision = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE meters (
            id INTEGER PRIMARY KEY,
            unit TEXT NOT NULL,
            channel TEXT NOT NULL,
            serial TEXT NOT NULL,
            installed TEXT NOT NULL,
            retired TEXT,
            CHECK (retired IS NULL OR retired > installed),
            UNIQUE(unit, channel, installed)
        )
    """)
    op.execute("""
        CREATE TABLE revisions (
            id INTEGER PRIMARY KEY,
            meter_id INTEGER NOT NULL REFERENCES meters(id),
            prior INTEGER UNIQUE REFERENCES revisions(id),
            received TEXT NOT NULL,
            measured TEXT NOT NULL,
            volume TEXT NOT NULL,
            source TEXT NOT NULL,
            adapter TEXT NOT NULL,
            external_id TEXT NOT NULL,
            estimated BOOLEAN NOT NULL,
            reset BOOLEAN NOT NULL,
            metadata_json TEXT NOT NULL,
            deleted BOOLEAN NOT NULL
        )
    """)
    op.execute("CREATE INDEX meter_history ON revisions(meter_id, measured)")
    op.execute("""
        CREATE UNIQUE INDEX original_external
        ON revisions(meter_id, source, adapter, external_id)
        WHERE prior IS NULL AND external_id <> ''
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a backup to avoid destroying reading history")
