"""Keep one operational checkpoint per stream and integration."""

from alembic import op

revision = "0005_diagnostics"
down_revision = "0004_handoff"


def upgrade() -> None:
    op.execute("""
        CREATE TABLE diagnostics (
            unit TEXT NOT NULL,
            channel TEXT NOT NULL,
            integration TEXT NOT NULL,
            result TEXT NOT NULL,
            PRIMARY KEY (unit, channel, integration)
        )
    """)


def downgrade() -> None:
    raise RuntimeError("Restore a compatible backup")
