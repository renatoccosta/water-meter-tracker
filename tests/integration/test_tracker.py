import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

from water_meter_tracker.domain import Conflict, Reading, Source
from water_meter_tracker.main import app, lifespan
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker

T = datetime(2024, 12, 27, tzinfo=UTC)
DAY = timedelta(days=1)


@pytest.fixture
def tracker(tmp_path: Path) -> Iterator[Tracker]:
    engine = open_database(tmp_path / "test.sqlite3")
    try:
        yield Tracker(engine)
    finally:
        engine.dispose()


def test_lifespan_and_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "nested" / "water.sqlite3"
    monkeypatch.setattr(app.state.settings, "database_path", str(path))

    async def start() -> None:
        async with lifespan(app):
            tracker: Tracker = app.state.tracker
            meter = tracker.install("A", "first", T)
            tracker.submit(Reading(meter.id, T, Decimal("74.000"), Source.MANUAL))

    asyncio.run(start())
    engine = open_database(path)
    try:
        with engine.connect() as db:
            assert (
                db.scalar(text("SELECT version_num FROM alembic_version")) == "0008_archive_costs"
            )
        assert Tracker(engine).points("A")[0].reading.resolution_ml == 1000
    finally:
        engine.dispose()


def test_backfill_correction_and_audit(tracker: Tracker) -> None:
    meter = tracker.install("A", "one", T)
    first = Reading(meter.id, T, Decimal("74.224"), Source.MANUAL)
    tracker.submit(first)
    tracker.submit(replace(first, measured=T + 9 * DAY, volume=Decimal("76.800")))
    middle = Reading(
        meter.id,
        T + 3 * DAY,
        Decimal("75.000"),
        Source.PROVIDER,
        "sample",
        "key",
        True,
        metadata='{"batch":1}',
    )
    record = tracker.submit(middle)
    assert tracker.submit(middle) == record
    assert [p.delta_ml for p in tracker.points("A")] == [0, 776000, 1800000]
    corrected = replace(middle, volume=Decimal("75.100"))
    with pytest.raises(Conflict, match="external_id"):
        tracker.submit(corrected)
    update = tracker.correct(record.id, corrected)
    assert tracker.correct(record.id, corrected) == tracker.submit(middle) == update
    assert [p.delta_ml for p in tracker.points("A")] == [0, 876000, 1700000]
    with pytest.raises(Conflict, match="stale"):
        tracker.delete(record.id)
    tombstone = tracker.delete(update.id)
    assert tracker.delete(update.id) == tracker.submit(middle) == tombstone
    assert [p.delta_ml for p in tracker.points("A")] == [0, 2576000]
    assert tracker.history(meter.id)[2:] == [record, update, tombstone]
    assert record.received.tzinfo == UTC
    assert tracker.correct(tombstone.id, corrected).deleted is False


def test_replacement_rolls_back_and_preserves_total(tracker: Tracker) -> None:
    old = tracker.install("A", "one", T)
    tracker.install("B", "two", T)
    tracker.install("A", "three", T, "garden")
    assert tracker.install("A", "one", T) == old
    with pytest.raises(Conflict):
        tracker.replace(old.id, "two", T + 2 * DAY)
    assert tracker.meters("A")[0] == old
    first = Reading(old.id, T, Decimal("50"), Source.HISTORICAL)
    tracker.submit(first)
    tracker.submit(replace(first, measured=T + DAY, volume=Decimal("51")))
    with pytest.raises(Conflict):
        tracker.retire(old.id, T + DAY)
    new = tracker.replace(old.id, "four", T + 2 * DAY)
    assert tracker.replace(old.id, "four", T + 2 * DAY) == new
    with pytest.raises(Conflict):
        tracker.submit(replace(first, measured=T + 2 * DAY))
    tracker.submit(Reading(new.id, T + 2 * DAY, Decimal("2"), Source.DEVICE))
    tracker.submit(Reading(new.id, T + 3 * DAY, Decimal("5"), Source.DEVICE))
    assert [p.total_ml for p in tracker.points("A")] == [0, 1000000, 1000000, 4000000]
    assert not tracker.points("B") and not tracker.points("A", "garden")


def test_reset_and_invalid_changes(tracker: Tracker) -> None:
    meter = tracker.install("A", "one", T)
    base = Reading(meter.id, T, Decimal("80"), Source.MANUAL)
    tracker.submit(base)
    low = replace(base, measured=T + DAY, volume=Decimal("0"))
    with pytest.raises(Conflict, match="decreasing"):
        tracker.submit(low)
    reset = tracker.submit(replace(low, reset=True))
    tracker.submit(replace(low, measured=T + 2 * DAY, volume=Decimal("2")))
    with pytest.raises(Conflict):
        tracker.delete(reset.id)
    with pytest.raises(Conflict):
        tracker.correct(reset.id, low)
    assert len(tracker.history(meter.id)) == 3
    assert tracker.points("A")[-1].total_ml == 2000000


def test_concurrent_replay_and_sources(tracker: Tracker) -> None:
    meter = tracker.install("A", "one", T)
    base = Reading(meter.id, T, Decimal("1.2"), Source.MANUAL)
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(tracker.submit, [base] * 8))
    assert len({row.id for row in rows}) == 1
    tracker.submit(replace(base, source=Source.DEVICE, volume=Decimal("1.201")))
    assert len(tracker.history(meter.id)) == 2
    assert len(tracker.points("A")) == 1
    assert tracker.points("A")[0].reading.ml == 1201000


def test_boundaries_and_duplicate_correction(tracker: Tracker) -> None:
    meter = tracker.install("A", "one", T)
    first = Reading(meter.id, T, Decimal("1.00"), Source.MANUAL)
    with pytest.raises(Conflict, match="outside_installation"):
        tracker.submit(replace(first, measured=T - DAY))
    with pytest.raises(LookupError):
        tracker.submit(replace(first, meter_id=999))
    record = tracker.submit(first)
    other = replace(first, measured=T + DAY, volume=Decimal("2.00"))
    tracker.submit(other)
    with pytest.raises(Conflict, match="duplicate_correction"):
        tracker.correct(record.id, other)
    with pytest.raises(Conflict, match="identity_changed"):
        tracker.correct(record.id, replace(first, source=Source.DEVICE))
    tracker.retire(meter.id, T + 2 * DAY)
    tracker.retire(meter.id, T + 2 * DAY)
    with pytest.raises(Conflict, match="outside_installation"):
        tracker.submit(replace(other, measured=T + 2 * DAY))
    assert len(tracker.history(meter.id)) == 2


def test_correction_moves_hour_and_replay_returns_latest(tracker: Tracker) -> None:
    meter = tracker.install("A", "one", T)
    first = Reading(meter.id, T, Decimal("1.000"), Source.DEVICE)
    record = tracker.submit(first)
    moved = replace(first, measured=T + DAY)
    update = tracker.correct(record.id, moved)
    assert tracker.points("A")[0].reading.measured == T + DAY
    deleted = tracker.delete(update.id)
    assert tracker.correct(record.id, moved) == deleted
    assert not tracker.points("A")
