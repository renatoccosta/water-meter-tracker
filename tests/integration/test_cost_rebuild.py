from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.allocation import UnresolvedCost
from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.cost_hours import calendar_totals, rebuild_cost_hours
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


def test_calendar_and_missing_closure(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "cost.db")
    store = BillingStore(engine, "A", "main")
    tracker = Tracker(engine)
    zone = ZoneInfo("America/Sao_Paulo")
    start = datetime(2024, 12, 31, 1, tzinfo=UTC)
    meter = tracker.install("A", "initial", start)
    key = store.add_cycle(Cycle(date(2024, 12, 30), date(2025, 1, 1)))
    store.record(Charge(CostSource.INVOICE, "i", 1, 900, key, date(2025, 2, 1)))
    with pytest.raises(UnresolvedCost, match="missing_closure"):
        rebuild_cost_hours(store, zone)
    for n, value in enumerate([0, 1, 3]):
        tracker.submit(Reading(meter.id, start + timedelta(days=n), Decimal(value), Source.MANUAL))
    hours = rebuild_cost_hours(store, zone)
    assert len(hours) == 2
    assert calendar_totals(hours, zone) == (
        {date(2024, 12, 1): 300, date(2025, 1, 1): 600},
        {2024: 300, 2025: 600},
    )
    engine.dispose()


def test_rebuild_after_replacement_and_edits(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "cost.db")
    store = BillingStore(engine, "A", "main")
    tracker = Tracker(engine)
    zone = ZoneInfo("UTC")
    start = datetime(2025, 1, 1, tzinfo=UTC)
    meter = tracker.install("A", "initial", start)

    def reading(day: int, value: int) -> Reading:
        return Reading(meter.id, start + timedelta(days=day), Decimal(value), Source.MANUAL)

    for day, value in [(0, 0), (4, 9), (6, 10)]:
        tracker.submit(reading(day, value))
    a, b, c = (date(2025, 1, d) for d in (1, 5, 7))
    store.add_tariff(Tariff("t", a, 100, (Tier(None, Decimal(1)),)))
    first = store.add_cycle(Cycle(a, b))
    assert rebuild_cost_hours(store, zone, open_cycle=Cycle(b, c))[-1].total_cents == 1100
    store.add_cycle(Cycle(b, c))
    assert rebuild_cost_hours(store, zone)[-1].total_cents == 1200
    store.record(Charge(CostSource.PROVIDER, "p", 1, 950, first))
    assert rebuild_cost_hours(store, zone)[-1].total_cents == 1150
    invoice = Charge(CostSource.INVOICE, "i", 1, 975, first)
    store.record(invoice)
    full = rebuild_cost_hours(store, zone)
    assert [h.total_cents for h in full] == [975, 1175]
    store.record(invoice)
    assert rebuild_cost_hours(store, zone) == full
    mid = tracker.submit(reading(1, 3))
    assert [h.delta_cents for h in rebuild_cost_hours(store, zone)] == [292, 683, 200]
    mid = tracker.correct(mid.id, reading(2, 3))
    moved = rebuild_cost_hours(store, zone)
    assert len(moved) == 3 and moved[0].start == start + timedelta(days=2)
    tracker.delete(mid.id)
    assert rebuild_cost_hours(store, zone) == full
    engine.dispose()
