from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.allocation import UnresolvedCost, allocate_closed, allocate_open
from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
from water_meter_tracker.domain import Reading, Source, reconcile
from water_meter_tracker.pricing import Estimate, Increment, estimate_cycle
from water_meter_tracker.reconciliation import Reconciliation

START = datetime(2024, 12, 30, tzinfo=UTC)
A, B, C = (START + timedelta(days=i) for i in (1, 2, 3))
PLAN = Tariff("lab", date.min, 2000, (Tier(None, Decimal("1")),))
EST = Estimate(
    Cycle(START.date(), C.date()),
    PLAN,
    (Increment(A, 3000000, 300), Increment(C, 7000000, 700)),
    10000000,
    3000,
    True,
)


def invoice(amount: int, estimate: Estimate | None = None) -> Reconciliation:
    charge = Charge(CostSource.INVOICE, "bill", 1, amount, 1)
    return Reconciliation(1, estimate, None, (charge,), ())


def test_progressive_rebuild_and_provider_priority() -> None:
    plan = Tariff(
        "sample", date.min, 0, (Tier(Decimal(15), Decimal("15.04")), Tier(None, Decimal("33.08")))
    )

    def build(extra: bool) -> Estimate:
        readings = [
            Reading(1, t, Decimal(v), Source.MANUAL)
            for t, v in [(START, 0), (A, 10), (B, 15), (C, 18)]
        ]
        if extra:
            readings.append(Reading(1, A + timedelta(hours=1), Decimal(11), Source.MANUAL))
        return estimate_cycle(EST.cycle, plan, reconcile(readings), ZoneInfo("UTC"))

    provider = Charge(CostSource.PROVIDER, "sample", 1, 31500, 1)
    r = Reconciliation(1, build(False), None, (), (provider,))
    assert [s.cents for s in allocate_closed(r).shares] == [14585, 7292, 9623]
    assert allocate_closed(replace(r, estimate=build(True))).total_cents == 31500
    zero = replace(invoice(0, EST), providers=(provider,))
    assert allocate_closed(zero).total_cents == 0


def test_exact_volume_fallback_and_utc_ties() -> None:
    weights = [(C, 1), (A.astimezone(timezone(timedelta(hours=5))), 1), (B, 1)]
    result = allocate_closed(invoice(10000), closing_at=C, reliable_volumes=weights)
    assert [(s.at, s.cents) for s in result.shares] == [(A, 3334), (B, 3333), (C, 3333)]
    assert result == allocate_closed(
        invoice(10000), closing_at=C, reliable_volumes=reversed(weights)
    )
    result = allocate_closed(invoice(900), closing_at=C, reliable_volumes=[(A, 1), (B, 2)])
    assert [s.cents for s in result.shares] == [300, 600]
    for total in (0, 1, 2, 97, 2**63 - 1):
        shares = allocate_closed(
            invoice(total), closing_at=C, reliable_volumes=[(A, 0), (B, 3), (C, 7)]
        )
        assert shares.total_cents == total and shares.shares[0].cents == 0
        assert all(s.cents >= 0 for s in shares.shares)


def test_fixed_and_closure_only() -> None:
    assert allocate_open(EST).total_cents == 1000
    result = allocate_closed(Reconciliation(1, EST, None, (), ()))
    assert result.total_cents == 3000
    assert [(s.at, s.cents) for s in result.shares] == [(A, 300), (C, 700), (C, 2000)]
    assert [s.cents for s in allocate_closed(invoice(2500, EST)).shares] == [150, 350, 2000]
    r = invoice(2000)
    average = replace(r, invoices=(replace(r.invoices[0], average=True),))
    charge = allocate_closed(average, closing_at=C)
    assert charge.average and charge.total_cents == 2000 and charge.shares[0].at == C
    zero = allocate_closed(r, closing_at=C, reliable_volumes=[(C, 0)])
    assert zero.total_cents == 2000 and zero.shares[0].basis == "closure"


def test_unresolved_is_not_zero() -> None:
    r = invoice(100)
    for data, reason in [
        (replace(r, invoices=()), "missing_amount"),
        (replace(r, invoices=r.invoices * 2), "ambiguous_charge"),
        (replace(r, estimate=EST), "uncertain_fixed_fee"),
        (
            replace(r, invoices=(), estimate=replace(EST, has_closing_reading=False)),
            "incomplete_estimate",
        ),
        (r, "missing_closure"),
    ]:
        with pytest.raises(UnresolvedCost, match=reason):
            allocate_closed(data)
    with pytest.raises(ValueError, match="timezone_required"):
        allocate_closed(r, closing_at=C.replace(tzinfo=None))
    with pytest.raises(ValueError, match="invalid_allocation_quantity"):
        allocate_closed(r, closing_at=C, reliable_volumes=[(A, -1)])


def test_replacement_keeps_tiers_and_zero_weights_use_volume() -> None:
    readings = [
        Reading(1, START, Decimal("20"), Source.MANUAL),
        Reading(1, A, Decimal("22"), Source.MANUAL),
        Reading(2, B, Decimal("3"), Source.MANUAL),
        Reading(2, C, Decimal("4"), Source.MANUAL),
    ]
    points = reconcile(readings)
    tariff = Tariff("test", date.min, 0, (Tier(Decimal(2), Decimal(1)), Tier(None, Decimal(4))))
    estimate = estimate_cycle(EST.cycle, tariff, points, ZoneInfo("UTC"))
    assert estimate.volume_ml == 3000000
    allocated = allocate_closed(invoice(900, estimate))
    assert [s.cents for s in allocated.shares] == [300, 0, 600]
    no_rates = estimate_cycle(EST.cycle, replace(tariff, tiers=()), points, ZoneInfo("UTC"))
    by_volume = allocate_closed(invoice(900, no_rates))
    assert [s.cents for s in by_volume.shares] == [600, 0, 300]
    assert all(s.basis == "volume" for s in by_volume.shares)
