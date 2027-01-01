from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.allocation import UnresolvedCost
from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.cost_checkpoints import confirm_cost, prepare_costs
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.persistence import open_database, remember_hours
from water_meter_tracker.services import Tracker

TARGET = "water_meter_tracker:dev_water_cost"
ZONE = ZoneInfo("UTC")


def test_restart_correction_and_removal(tmp_path: Path) -> None:
    path = tmp_path / "cost.db"
    engine = open_database(path)
    store = BillingStore(engine, "A", "main")
    tracker = Tracker(engine)
    t = datetime(2025, 1, 1, tzinfo=UTC)
    day = timedelta(days=1)
    meter = tracker.install("A", "first", t)

    def reading(n: int) -> Reading:
        return Reading(meter.id, t + n * day, Decimal(n), Source.MANUAL)

    tracker.submit(reading(0))
    mid = tracker.submit(reading(1))
    tracker.submit(reading(2))
    tracker.submit(reading(4))
    a, b, c = (reading(n).measured.date() for n in (0, 2, 4))
    store.add_tariff(Tariff("t", a, 0, (Tier(None, Decimal(1)),)))
    first = store.add_cycle(Cycle(a, b))
    store.add_cycle(Cycle(b, c))
    batch = prepare_costs(store, TARGET, ZONE)
    assert [p.hour.total_cents for p in batch] == [100, 200, 400]
    assert confirm_cost(engine, batch[0])
    assert confirm_cost(engine, batch[0])
    engine.dispose()
    engine = open_database(path)
    store = BillingStore(engine, "A", "main")
    assert prepare_costs(store, TARGET, ZONE) == batch[1:]
    store.record(Charge(CostSource.INVOICE, "bill", 1, 300, first))
    updated = prepare_costs(store, TARGET, ZONE)
    assert [p.hour.total_cents for p in updated] == [150, 300, 500]
    assert not confirm_cost(engine, batch[-1])
    assert all(confirm_cost(engine, p) for p in updated)
    assert not prepare_costs(store, TARGET, ZONE)
    Tracker(engine).delete(mid.id)
    changed = prepare_costs(store, TARGET, ZONE)
    assert [(p.hour.delta_cents, p.hour.total_cents) for p in changed] == [(0, 0), (300, 300)]
    store.record(Charge(CostSource.INVOICE, "other", 1, 400, first))
    with pytest.raises(UnresolvedCost):
        prepare_costs(store, TARGET, ZONE)
    store.record(Charge(CostSource.INVOICE, "other", 2, 400))
    assert prepare_costs(store, TARGET, ZONE) == changed
    engine.dispose()


def test_exclusive_bindings(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "cost.db")
    store = BillingStore(engine, "A", "main")
    water = "water_meter_tracker:dev_water"
    remember_hours(engine, water, "A", "main", [])
    assert not prepare_costs(store, TARGET, ZONE)
    with pytest.raises(ValueError, match="already_bound"):
        prepare_costs(store, water, ZONE)
    with pytest.raises(ValueError, match="already_bound"):
        remember_hours(engine, TARGET, "A", "main", [])
    with pytest.raises(ValueError, match="already_bound"):
        prepare_costs(BillingStore(engine, "B", "main"), TARGET, ZONE)
    engine.dispose()


def test_uncovered_period_blocks_delivery(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "gap.db")
    store = BillingStore(engine, "A", "main")
    a, b, c, d = (datetime(2025, 1, i, tzinfo=UTC).date() for i in range(1, 5))
    store.add_cycle(Cycle(a, b))
    store.add_cycle(Cycle(c, d))
    with pytest.raises(UnresolvedCost, match="cycle_gap"):
        prepare_costs(store, TARGET, ZONE, through=d)
    engine.dispose()
