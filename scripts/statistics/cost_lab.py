"""Disposable Energy lab: synthetic cost corrections through the packaged client."""

import asyncio
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from pydantic import SecretStr
from water_meter_tracker.allocation import UnresolvedCost
from water_meter_tracker.cost_hours import rebuild_cost_hours

from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.config import Settings
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.integrations.home_assistant import (
    Recorder,
    connection,
    synchronize,
    synchronize_costs,
)
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker

zone = ZoneInfo("America/Sao_Paulo")
start = datetime(2026, 12, 30, 8, tzinfo=zone)
day = timedelta(days=1)


async def main():
    s = Settings(
        unit="lab",
        timezone=zone.key,
        ha_enabled=True,
        cost_enabled=True,
        ha_url="ws://127.0.0.1:8123/api/websocket",
        ha_token=SecretStr(sys.stdin.read()),
    )
    water, cost = s.water_statistic_id, s.cost_statistic_id
    engine = open_database(Path("/tmp/lab.db"))
    tracker = Tracker(engine)
    store = BillingStore(engine, "lab", "main")
    meter = tracker.install("lab", "synthetic", start)

    def reading(at, value):
        return Reading(meter.id, at, Decimal(value), Source.MANUAL)

    for i, value in enumerate([10, 11, 13]):
        tracker.submit(reading(start + i * day, value))
    store.add_tariff(Tariff("flat", start.date(), 0, (Tier(None, Decimal("3.50")),)))
    key = store.add_cycle(Cycle(start.date(), (start + 2 * day).date()))

    async def check(cents):
        await synchronize(tracker, s)
        await synchronize_costs(tracker, s)
        assert await synchronize_costs(tracker, s) is None
        costs = rebuild_cost_hours(store, zone)
        assert costs[-1].total_cents == cents
        expected = {cost: [(h.start, h.delta_cents) for h in costs], water: []}
        previous = 0
        for h in tracker.statistics("lab"):
            expected[water].append((h.start, h.total_ml - previous))
            previous = h.total_ml
        async with connection(s, cost) as ws:
            for period in ("hour", "day", "month", "year"):
                data = await ws.call(
                    "recorder/statistics_during_period",
                    statistic_ids=[water, cost],
                    period=period,
                    types=["change", "sum"],
                    start_time="2026-12-01T00:00:00-03:00",
                    end_time="2027-02-01T00:00:00-03:00",
                )
                fmt = {"hour": "%Y%m%d%H", "day": "%Y%m%d", "month": "%Y%m", "year": "%Y"}[period]
                for target, scale in ((cost, 100), (water, 1000000)):
                    buckets = {}
                    for at, delta in expected[target]:
                        bucket = at.astimezone(zone).strftime(fmt)
                        buckets[bucket] = buckets.get(bucket, 0) + delta
                    total = 0
                    for row in data[target]:
                        bucket = datetime.fromtimestamp(row["start"] // 1000, zone).strftime(fmt)
                        delta = buckets.pop(bucket, 0)
                        total += delta
                        assert abs(row["change"] * scale - delta) < Decimal("0.0001"), (
                            period,
                            target,
                            row,
                            delta,
                        )
                        assert abs(row["sum"] * scale - total) < Decimal("0.0001")
                    assert not any(buckets.values())
        print("Hour/day/month/year and replay OK:", cents)

    await check(1050)
    mid = tracker.submit(reading(start + day + timedelta(hours=2), "11.5"))
    await check(1050)
    mid = tracker.correct(mid.id, reading(start + day + timedelta(hours=3), "11.5"))
    await check(1050)
    tracker.delete(mid.id)
    await check(1050)
    store.record(Charge(CostSource.PROVIDER, "provider", 1, 950, key))
    await check(950)
    store.record(Charge(CostSource.INVOICE, "lab", 1, 0, key))
    await check(0)
    store.record(Charge(CostSource.INVOICE, "lab", 2, 975, key))
    original = Recorder.call

    async def interrupt(client, command, **params):
        if command == "recorder/import_statistics":
            assert len(params["stats"]) >= 2
            params["stats"] = params["stats"][:1]
            await original(client, command, **params)
            raise InterruptedError
        return await original(client, command, **params)

    with patch.object(Recorder, "call", interrupt):
        try:
            await synchronize_costs(tracker, s)
        except InterruptedError:
            pass
        else:
            raise AssertionError("No interrupted import")
    engine.dispose()
    engine = open_database(Path("/tmp/lab.db"))
    tracker = Tracker(engine)
    store = BillingStore(engine, "lab", "main")
    await check(975)

    # Separate cost-only stream: fixed fee without volume and incomplete evidence.
    other = s.model_copy(update={"unit": "fee", "cost_statistic_id": "water_meter_tracker:lab_fee"})
    fees = BillingStore(engine, "fee", "main")
    fee_meter = tracker.install("fee", "fee", start)
    fees.add_tariff(Tariff("fixed", start.date(), 125, ()))
    fees.add_cycle(Cycle(start.date(), (start + 2 * day).date()))
    for i in (0, 1):
        tracker.submit(Reading(fee_meter.id, start + i * day, Decimal(0), Source.MANUAL))
    try:
        await synchronize_costs(tracker, other)
    except UnresolvedCost as exc:
        assert str(exc) == "incomplete_estimate"
    else:
        raise AssertionError("Partial estimate exported")
    tracker.submit(Reading(fee_meter.id, start + 2 * day, Decimal(0), Source.MANUAL))
    assert await synchronize_costs(tracker, other)
    async with connection(other, other.cost_statistic_id) as ws:
        data = await ws.call(
            "recorder/statistics_during_period",
            statistic_ids=[other.cost_statistic_id],
            period="day",
            types=["change"],
            start_time=start.isoformat(),
            end_time=(start + 3 * day).isoformat(),
        )
        assert [r["change"] for r in data[other.cost_statistic_id]] == [Decimal("1.25")]
    print("Incomplete cycle blocked; fixed-only charge OK")
    fees.add_cycle(Cycle((start - 3 * day).date(), (start - day).date()))
    try:
        await synchronize_costs(tracker, other)
    except UnresolvedCost as exc:
        assert str(exc) == "cycle_gap"
    else:
        raise AssertionError("Uncovered cycle exported")
    async with connection(s, cost) as ws:
        source = {"type": "water", "stat_energy_from": water, "stat_cost": cost}
        await ws.call("energy/save_prefs", energy_sources=[source])
        prefs = await ws.call("energy/get_prefs")
        assert source.items() <= prefs["energy_sources"][0].items()
    engine.dispose()


asyncio.run(main())
