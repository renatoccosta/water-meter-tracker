from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.billing import Cycle, Tariff, Tier
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


def test_rebuild(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "water.db")
    tracker = Tracker(engine)
    store = BillingStore(engine, "A", "main")
    zone = ZoneInfo("America/Sao_Paulo")
    t = datetime(2025, 1, 2, 1, tzinfo=UTC)
    day = timedelta(days=1)
    meter = tracker.install("A", "initial", t)
    a, b, c = (date(2025, 1, d) for d in (1, 5, 7))
    key = store.add_cycle(Cycle(a, b))

    def estimate():
        return store.estimate(key, zone)

    with pytest.raises(ValueError, match="missing_tariff"):
        estimate()
    store.add_tariff(Tariff("first", a, 50, (Tier(D(15), D(10)), Tier(None, D(22)))))
    store.add_tariff(Tariff("second", b, 0, (Tier(None, D(1)),)))
    with pytest.raises(ValueError, match="baseline"):
        estimate()

    def reading(n: int, value: str) -> Reading:
        return Reading(meter.id, t + n * day, D(value), Source.MANUAL)

    tracker.submit(reading(0, "100"))
    tracker.submit(reading(1, "114"))
    assert not estimate().has_closing_reading
    last = tracker.submit(reading(4, "116"))
    full = estimate()
    assert full.has_closing_reading and full.amount_cents == 17250
    assert [i.delta_cents for i in full.increments] == [14000, 3200]
    mid = tracker.submit(reading(2, "115"))
    assert [i.delta_cents for i in estimate().increments] == [14000, 1000, 2200]
    tracker.delete(mid.id)
    assert estimate() == full
    tracker.correct(last.id, reading(4, "117"))
    assert estimate().amount_cents == 19450
    tracker.submit(reading(6, "118"))
    assert store.estimate(store.add_cycle(Cycle(b, c)), zone).amount_cents == 100
    store.add_tariff(Tariff("change", date(2025, 1, 3), 0, ()))
    with pytest.raises(ValueError, match="mid_cycle"):
        estimate()
    engine.dispose()
