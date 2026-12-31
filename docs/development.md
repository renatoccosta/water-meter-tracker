# Development

Use the standalone Compose file in the README. Never merge it with production. Inspect listeners with `ss -ltn` before starting. Ports 8081 and 8082 were occupied during bootstrap. Override WMT_DEV_PORT if 18081 is busy. Both files bind to loopback. Remote access requires a separately reviewed route or SSH tunnel.

| Resource | Development | Production |
| --- | --- | --- |
| Compose file | compose.dev.yaml | compose.yaml |
| Project and container | water-meter-tracker-dev | water-meter-tracker |
| HTTP port | 18081 | 8080 |
| Named volume at /data | dev_data | data |
| MQTT prefix | water_meter_tracker/dev/ | water_meter_tracker/ |
| Water ID | water_meter_tracker:dev_water | water_meter_tracker:water |
| Code | read-only src mount with reload | WMT_IMAGE with explicit release tag |

See .env.example for overrides. Compose maps WMT_DEV_ settings to WMT_ settings inside the development container. Direct runs use WMT_DATABASE_PATH, WMT_MQTT_PREFIX, WMT_WATER_STATISTIC_ID and WMT_TIMEZONE. See [integration settings](integrations.md) for the optional output workers.

## Local checks

Docker alone suffices. The checks target installs locked development dependencies, including a project-local Node runtime for Pyright. The runtime image excludes them. Both use a pinned Python image and the build uses uv 0.9.30.

```sh
docker build --target checks .
docker build -t water-meter-tracker:stage0-local .
docker compose -f compose.dev.yaml config -q
WMT_IMAGE=ghcr.io/example/water-meter-tracker:0.1.0 docker compose -f compose.yaml config -q
```

If Python 3.13 and uv are already available, use the project virtual environment instead.

```sh
uv sync --locked
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked pyright
uv run --locked pytest -q
uv run --locked uvicorn water_meter_tracker.main:app --app-dir src --host 127.0.0.1 --port 18081
```

Keep uv.lock under version control. Refresh with uv lock after intentional dependency edits. Review the Docker context allowlist when adding source or tests. Use only synthetic data.

## Releases

CI validates both configurations, checks and runtime build. Release publication runs on a pushed stable vX.Y.Z tag matching pyproject.toml or a manual dispatch on that tag. Use protected tags and obtain authorization before triggering either path. The workflow uses the built-in token and publishes ghcr.io/<owner>/water-meter-tracker:X.Y.Z. No host deployment is configured. Production requires WMT_IMAGE. No image has been published during bootstrap.

## Stage 2 core

Startup upgrades WMT_DATABASE_PATH through packaged Alembic revisions before accepting traffic. The default standalone path is data/water.sqlite3. Compose uses /data/water.sqlite3. Back up existing databases before upgrades. Revision 0001_core intentionally has no destructive downgrade.

For a synthetic example from the repository root with a synced environment, run the following in a Python session started with `PYTHONPATH=src uv run --locked python`.

```python
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from water_meter_tracker.domain import Reading, Source, hourly
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker

with TemporaryDirectory() as folder:
    engine = open_database(Path(folder) / "example.sqlite3")
    try:
        tracker = Tracker(engine)
        start = datetime(2024, 1, 1, tzinfo=UTC)
        meter = tracker.install("sample", "meter-1", start)
        tracker.submit(Reading(meter.id, start, Decimal("1.000"), Source.MANUAL))
        tracker.submit(Reading(meter.id, start.replace(hour=2), Decimal("1.125"), Source.DEVICE))
        assert hourly(tracker.points("sample"))[-1].total_ml == 125000
    finally:
        engine.dispose()
```

Use Tracker.history for audit records, correct and delete with the current revision ID, and meters, retire and replace for installations. The synchronous service is available as app.state.tracker during application lifespan. Future async endpoints should move blocking calls to a worker thread.

## Stage 4 manual entry

See [API configuration and the disposable HA lab](manual-entry.md) and [ADR 0010](decisions/0010-manual-api.md).

## Stage 9.6 financial integration lab

Run from the repository root with Docker:

```sh
sh scripts/statistics/manual.sh --browser
sh scripts/statistics/outputs.sh
```

The first command creates an internal network and disposable HA, Mosquitto
and WMT containers sharing loopback. No host ports, production tokens or
existing databases are needed. The API uses temporary SQLite storage. The
lab seeds a synthetic provider charge through the billing store, not the
live portal. It compares the API, the HA Costs REST sensor, MQTT Discovery
entities and persistent notifications before and after the provider charge
and invoice changes. It waits for observable state instead of assuming the
REST coordinator and MQTT publisher refresh at the same time.

Omit `--browser` to skip the additional Chromium image. Browser checks use
synthetic credentials on the same isolated network and assert visible
content and absence of HA error cards at desktop and mobile widths. They
do not replace manual accessibility or layout review. The second command
independently checks retained topics, availability, discovery and existing
water statistics delivery. Neither command enables financial Energy export.
