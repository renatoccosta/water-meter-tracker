import asyncio
import json
import tomllib
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from water_meter_tracker.api import router
from water_meter_tracker.config import Settings
from water_meter_tracker.diagnostics import Diagnostics
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.integrations import hidroluz, workers
from water_meter_tracker.integrations.mqtt import diagnostic_discovery, diagnostic_state
from water_meter_tracker.main import lifespan
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


def test_schedule() -> None:
    settings = Settings(timezone="America/Sao_Paulo")
    slot = datetime(2026, 12, 30, 11, tzinfo=UTC)
    assert hidroluz.next_slot(slot - timedelta(seconds=1), settings) == slot
    assert hidroluz.next_slot(slot, settings) == slot + timedelta(days=1)
    dst = Settings(timezone="America/New_York", hidroluz_schedule="02:30")
    assert hidroluz.next_slot(datetime(2026, 3, 8, tzinfo=UTC), dst) == datetime(
        2026, 3, 8, 7, 30, tzinfo=UTC
    )
    for schedule in ("8:15", "24:00", "23:60", "08:00:00"):
        with pytest.raises(ValueError):
            Settings(hidroluz_schedule=schedule)
    with pytest.raises(ValueError):
        Settings(reading_stale_days=0)
    with pytest.raises(ValueError):
        Settings(timezone="Not/AZone")


def test_checkpoint_and_staleness(tmp_path: Path) -> None:
    path = tmp_path / "test.sqlite3"
    tracker = Tracker(open_database(path))
    settings = Settings(unit="test", hidroluz_enabled=True)
    diag = Diagnostics(tracker, settings)
    assert diag.snapshot()["reading_stale"] is None
    start = datetime(2025, 1, 1, tzinfo=UTC)
    m = tracker.install("test", "sample", start)
    tracker.submit(Reading(m.id, start, Decimal("1"), Source.MANUAL))
    boundary = start + timedelta(days=35)
    assert diag.snapshot(boundary - timedelta(seconds=1))["reading_stale"] is False
    diag.start("hidroluz")
    diag.finish("hidroluz", added=0, conflicts=1, flow=True)
    snap = diag.snapshot(boundary)
    assert (
        snap["version"] == tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    )
    assert snap["reading_stale"] is True and snap["reading_age_days"] == 35
    assert snap["integrations"]["hidroluz"]["status"] == "WARNING"
    diag.start("hidroluz")
    diag.finish("hidroluz", "network_error")
    tracker.engine.dispose()
    tracker = Tracker(open_database(path))
    snap = Diagnostics(tracker, settings).snapshot(boundary)
    row = snap["integrations"]["hidroluz"]
    assert (
        row["last_success"]
        and row["consecutive_failures"] == 1
        and row["last_error"] == "network_error"
    )
    assert snap["status"] == "ERROR"
    messages = diagnostic_discovery(settings)
    state = json.loads(diagnostic_state(snap))
    assert state["reading_stale"] == "ON" and state["hidroluz_continuous_flow"] == "ON"
    assert all("state_class" not in json.loads(v) for v in messages.values())
    assert len({json.loads(v)["unique_id"] for v in messages.values()}) == len(messages)
    assert (
        Diagnostics(tracker, Settings(unit="other", hidroluz_enabled=True)).snapshot()[
            "integrations"
        ]["hidroluz"]["status"]
        == "PENDING"
    )
    tracker.engine.dispose()


def test_manual_poll(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        called = asyncio.Event()
        release = asyncio.Event()

        async def fake(path: Path) -> list[hidroluz.Period]:
            called.set()
            await release.wait()
            raise httpx.ConnectError("private-details")

        monkeypatch.setattr(hidroluz, "fetch", fake)
        settings = Settings(
            database_path=str(tmp_path / "app.db"),
            unit="test",
            api_token=SecretStr("sample-token"),
            hidroluz_enabled=True,
        )
        app = FastAPI()
        app.include_router(router)
        app.state.settings = settings
        async with (
            lifespan(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/"
            ) as client,
        ):
            assert (await client.get("diagnostics")).status_code == 401
            assert (await client.post("hidroluz/poll")).status_code == 401
            client.headers["Authorization"] = "Bearer sample-token"
            before = (await client.get("diagnostics")).json()["integrations"]["hidroluz"][
                "next_poll"
            ]
            assert before and not called.is_set()
            assert (await client.post("hidroluz/poll")).status_code == 202
            await asyncio.wait_for(called.wait(), 2)
            assert (await client.post("hidroluz/poll")).status_code == 409
            release.set()
            async with asyncio.timeout(4):
                while app.state.diagnostics.request.is_set():
                    await asyncio.sleep(0.01)
            reply = await client.get("diagnostics")
            assert "private-details" not in reply.text and "sample-token" not in reply.text
            result = reply.json()["integrations"]["hidroluz"]
            assert result["next_poll"] == before and result["last_error"] == "network_error"
            assert result["retry_at"] or datetime.fromisoformat(before) <= datetime.now(
                UTC
            ) + timedelta(minutes=15)
        settings.hidroluz_enabled = False
        async with (
            lifespan(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"Authorization": "Bearer sample-token"},
            ) as client,
        ):
            assert (await client.post("/api/v1/hidroluz/poll")).status_code == 409

    asyncio.run(exercise())


def test_scheduled_poll(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        engine = open_database(tmp_path / "scheduled.db")
        settings = Settings(unit="sample", hidroluz_enabled=True)
        triggered = asyncio.Event()
        original = hidroluz.next_slot
        first = True

        def soon(now: datetime, config: Settings) -> datetime:
            nonlocal first
            if first:
                first = False
                return now + timedelta(milliseconds=20)
            return original(now, config)

        async def denied(path: Path) -> list[hidroluz.Period]:
            triggered.set()
            raise hidroluz.PortalError("no_details_or_login_rejected")

        monkeypatch.setattr(hidroluz, "next_slot", soon)
        monkeypatch.setattr(hidroluz, "fetch", denied)
        async with workers(Tracker(engine), settings) as diag:
            async with asyncio.timeout(4):
                await triggered.wait()
                while diag.request.is_set():
                    await asyncio.sleep(0.01)
            assert diag.retry_at is None
            assert diag.snapshot()["integrations"]["hidroluz"]["consecutive_failures"] == 1
        engine.dispose()

    asyncio.run(exercise())


def test_upgrade_preserves_existing_readings(tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    from water_meter_tracker import persistence

    path = tmp_path / "previous.db"
    previous = create_engine(f"sqlite:///{path}")
    config = Config()
    config.set_main_option(
        "script_location", str(Path(persistence.__file__).with_name("migrations"))
    )
    with previous.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0004_handoff")
    tracker = Tracker(previous)
    measured = datetime(2024, 1, 1, tzinfo=UTC)
    meter = tracker.install("test", "fixture", measured)
    tracker.submit(Reading(meter.id, measured, Decimal("12.345"), Source.MANUAL))
    before = tracker.statistics("test")
    previous.dispose()
    engine = open_database(path)
    try:
        assert Tracker(engine).statistics("test") == before
        with engine.connect() as db:
            assert db.exec_driver_sql("SELECT count(*) FROM diagnostics").scalar() == 0
            assert db.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
    finally:
        engine.dispose()


def test_cost_failure_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from water_meter_tracker.integrations import home_assistant

    async def exercise() -> None:
        tracker = Tracker(open_database(tmp_path / "d.db"))
        settings = Settings(
            unit="A",
            ha_enabled=True,
            cost_enabled=True,
            ha_url="ws://localhost",
            ha_token=SecretStr("synthetic"),
        )
        hour = datetime(2025, 1, 1, tzinfo=UTC)
        attempts = 0

        async def cost(tracker: Tracker, settings: Settings) -> datetime:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("sensitive invoice details")
            return hour

        async def water(tracker: Tracker, settings: Settings) -> datetime:
            return hour

        monkeypatch.setattr(home_assistant, "synchronize_costs", cost)
        monkeypatch.setattr(home_assistant, "synchronize", water)
        async with workers(tracker, settings) as diag:
            async with asyncio.timeout(5):
                while True:
                    results = diag.snapshot()["integrations"]
                    if (
                        results["costs"]["status"] == "ERROR"
                        and results["home_assistant"]["status"] == "OK"
                    ):
                        break
                    await asyncio.sleep(0.01)
                assert results["costs"]["last_error"] == "sync_failed"
                assert "sensitive invoice" not in caplog.text
                while diag.snapshot()["integrations"]["costs"]["status"] != "OK":
                    await asyncio.sleep(0.02)
            assert attempts == 2
        saved = Diagnostics(tracker, settings)
        saved.finish("costs")
        state = json.loads(diagnostic_state(saved.snapshot()))
        assert state["costs_last_success"] and state["costs_consecutive_failures"] == 0
        assert any("costs_pending_hours" in key for key in diagnostic_discovery(settings))
        tracker.engine.dispose()

    asyncio.run(exercise())
