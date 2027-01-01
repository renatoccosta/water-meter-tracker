#!/bin/sh
# Synthetic, network-isolated upgrade and restore. No production paths.
set -eu
old=ghcr.io/renatoccosta/water-meter-tracker@sha256:03eaa7f44f613354b1c71ea1cfda4dcf7efbb6452b77a76c1e187409c141ff9b
image=${1:-$(docker build -q .)}
work=$(mktemp -d)
trap 'rm -f "$work/test.db" "$work/backup.db" "$work/restored.db"; rmdir "$work"' EXIT
run_check() {
    docker run --rm -i --network none --read-only --cap-drop ALL --user "$(id -u):$(id -g)" \
        -v "$work:/check" -e PYTHONPATH=/app/src "$1" python - "$2" <<'PY'
import sqlite3
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.persistence import open_database, remember_hours
from water_meter_tracker.services import Tracker

stage = sys.argv[1]
path = Path("/check/restored.db" if stage == "restore" else "/check/test.db")
engine = open_database(path)
tracker = Tracker(engine)
at = datetime(2025, 1, 1, tzinfo=UTC)
if stage == "seed":
    meter = tracker.install("test", "synthetic", at)
    tracker.submit(Reading(meter.id, at, Decimal("10.125"), Source.MANUAL))
    remember_hours(engine, "fixture", "test", "main", [at])
assert remember_hours(engine, "fixture", "test", "main", []) == {at}
assert tracker.points("test")[0].reading.ml == 10125000
with engine.connect() as db:
    version = db.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one()
    assert version == ("0008_archive_costs" if stage == "upgrade" else "0005_diagnostics")
    if stage == "upgrade":
        assert db.exec_driver_sql("SELECT kind FROM statistics_targets").scalar_one() == "water"
        for table in ("charges", "cost_hours", "archive_costs"):
            assert db.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 0
    assert db.exec_driver_sql("PRAGMA integrity_check").scalar_one() == "ok"
    assert not db.exec_driver_sql("PRAGMA foreign_key_check").first()
engine.dispose()
if stage == "seed":
    with sqlite3.connect(path) as src, sqlite3.connect("/check/backup.db") as backup:
        src.backup(backup)
print(stage, version, "OK")
PY
}
run_check "$old" seed
run_check "$image" upgrade
run_check "$image" upgrade
cp "$work/backup.db" "$work/restored.db"
run_check "$old" restore
