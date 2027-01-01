from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.billing_rehearsal import rehearse
from water_meter_tracker.consumption import Usage, archive
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


@pytest.fixture
def split_archive(tmp_path: Path) -> Path:
    source = tmp_path / "source.db"
    engine = open_database(source)
    tracker = Tracker(engine)
    start = datetime(2024, 12, 30, tzinfo=UTC)
    end = start + timedelta(days=3)
    meter = tracker.install("A", "test", start)
    archive(
        engine,
        [
            Usage(
                "x",
                (start + timedelta(hours=i)).isoformat(),
                str(i),
                "UTC",
                "m³",
                str(v),
                v * 1000000,
            )
            for i in range(73)
            for v in [1 if i == 24 else 3 if i == 72 else 0]
        ],
    )
    tracker.bind_archive("x", Reading(meter.id, end, Decimal("15"), Source.HISTORICAL))
    engine.dispose()
    original = source.read_bytes()
    dest = tmp_path / "trial.db"
    evidence = tmp_path / "e.csv"
    evidence.write_text(
        "source,reference,competence,due,usage_month,start,end,volume_ml,amount_cents,average\n"
        "invoice,o,2024-12,,2024-11,,,,50,0\n"
        "statement,s,2025-01,,,2024-12-30,2024-12-31,1000000,125,0\n"
        "provider,p,,,,2024-12-31,2025-01-01,2000000,300,0\n"
        "invoice,i,2025-02,,,,,,250,1\n"
    )
    plan = tmp_path / "plan.csv"
    plan.write_text(
        "archive_day,end,invoice,support,amount_cents,reason,closing_m3\n"
        ",,o,,50,prior,\n2024-12-31,2024-12-31,,s,125,fallback,\n"
        "2025-01-02,2025-01-01,i,p,250,average,14\n"
    )

    def run():
        return rehearse(source, dest, evidence, plan, "A", "main", ZoneInfo("UTC"))

    good = plan.read_text()
    for bad in (
        good.replace(",14", ",13"),
        good.replace(",250", ",251"),
        good.split("2025-01-02")[0],
    ):
        plan.write_text(bad)
        with pytest.raises(ValueError):
            run()
        assert not dest.exists()
    plan.write_text(good)
    report = run()
    assert report["consumption_years"] == {"2024": 125, "2025": 250}
    assert report["invoice_years"] == {"2024": 50, "2025": 250}
    assert report["unbilled_ml"] == 1000000
    assert report["selected_cents"] == 375
    with pytest.raises(FileExistsError):
        run()
    assert source.read_bytes() == original
    assert report["hours"] == [
        {
            "start": "2024-12-31T00:00:00+00:00",
            "delta_cents": 125,
            "total_cents": 125,
            "estimated": False,
        },
        {
            "start": "2025-01-01T12:00:00+00:00",
            "delta_cents": 250,
            "total_cents": 375,
            "estimated": True,
        },
    ]
    return dest


def test_both_calendars_and_residual(split_archive: Path) -> None:
    dest = split_archive
    start = datetime(2024, 12, 30, tzinfo=UTC)
    end = start + timedelta(days=3)
    from water_meter_tracker.allocation import UnresolvedCost
    from water_meter_tracker.billing import Charge, CostSource
    from water_meter_tracker.billing_store import BillingStore
    from water_meter_tracker.cost_checkpoints import prepare_costs
    from water_meter_tracker.cost_hours import rebuild_cost_hours

    engine = open_database(dest)
    store = BillingStore(engine, "A", "main")
    zone = ZoneInfo("UTC")
    assert not BillingStore(engine, "B", "main").archive_costs()
    first, last = store.cycles()
    with pytest.raises(ValueError, match="invalid_archive_cost"):
        store.bind_archive_cost(first, "x", start.isoformat(), 1000000, start, None)
    with pytest.raises(ValueError, match="missing_tariff"):
        rebuild_cost_hours(store, zone, through=end.date())
    with pytest.raises(UnresolvedCost, match="timezone_mismatch"):
        rebuild_cost_hours(store, ZoneInfo("America/Sao_Paulo"))
    store.record(Charge(CostSource.INVOICE, "replacement", 1, 0, first))
    hours = rebuild_cost_hours(store, zone)
    assert [h.total_cents for h in hours] == [0, 250]
    batch = prepare_costs(store, "water_meter_tracker:lab", zone, through=store.cycles()[last].end)
    assert tuple(item.hour for item in batch) == hours
    store.record(Charge(CostSource.INVOICE, "other", 1, 200, last))
    with pytest.raises(UnresolvedCost, match="ambiguous_charge"):
        rebuild_cost_hours(store, zone)
    engine.dispose()


@pytest.mark.parametrize("priced", [True, False])
def test_residual_once(split_archive: Path, priced: bool) -> None:
    from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
    from water_meter_tracker.billing_store import BillingStore
    from water_meter_tracker.cost_hours import rebuild_cost_hours

    engine = open_database(split_archive)
    store = BillingStore(engine, "A", "main")
    tracker = Tracker(engine)
    zone = ZoneInfo("UTC")
    anchor = tracker.points("A")[0].reading
    day = timedelta(days=1)
    opening = anchor.measured.date() - day
    closing = opening + 2 * day

    def projection():
        return rebuild_cost_hours(store, zone, through=closing)

    if priced:
        store.add_tariff(
            Tariff("rate", opening, 50, (Tier(Decimal(1), Decimal(1)), Tier(None, Decimal(2))))
        )
        assert [h.delta_cents for h in projection()] == [125, 250, 100]

    def submit(n: int, value: int) -> Reading:
        return Reading(anchor.meter_id, anchor.measured + n * day, Decimal(value), Source.MANUAL)

    last = tracker.submit(submit(1, 17))
    if priced:
        assert [h.delta_cents for h in projection()] == [125, 250, 100, 400]
        tracker.correct(last.id, submit(1, 18))
        assert [h.delta_cents for h in projection()] == [125, 250, 100, 600]
    water = tracker.statistics("A")
    key = store.add_cycle(Cycle(opening, closing))
    if priced:
        estimate = store.estimate(key, zone)
        assert (estimate.volume_ml, estimate.amount_cents) == (4000000, 750)
        assert [h.delta_cents for h in projection()] == [125, 250, 100, 650]
    store.record(Charge(CostSource.INVOICE, "new", 1, 400 if priced else 300, key))
    hours = projection()
    assert [h.delta_cents for h in hours] == (
        [125, 250, 50, 350] if priced else [125, 250, 100, 200]
    )
    assert hours[2].start == anchor.measured
    assert projection() == hours and tracker.statistics("A") == water
    assert water[-1].total_ml == (7000000 if priced else 6000000)
    if priced:
        tracker.submit(submit(2, 19))
        after = store.estimate_period(Cycle(closing, closing + day), zone)
        assert after.volume_ml == 1000000 and after.amount_cents == 150
        with engine.begin() as db:
            db.exec_driver_sql("UPDATE archive_costs SET closing_m3='11' WHERE estimated=1")
        with pytest.raises(ValueError, match="invalid_archive_handoff"):
            projection()
    engine.dispose()
