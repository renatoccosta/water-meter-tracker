"""Rebuildable individual estimates. No invoices, provider amounts or I/O."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

from .billing import Cycle, Tariff
from .domain import Point


def cost_cents(tariff: Tariff, volume_ml: int) -> int:
    """Round the cumulative charge once, half up, without Decimal context loss."""
    if type(volume_ml) is not int or volume_ml < 0:
        raise ValueError("invalid_consumption")
    volume = Fraction(volume_ml, 1_000_000)
    lower = Fraction(0)
    cents = Fraction(tariff.fixed_cents)
    for tier in tariff.tiers:
        upper = volume if tier.upper_m3 is None else min(volume, Fraction(tier.upper_m3))
        cents += (upper - lower) * Fraction(tier.rate_brl) * 100
        lower = upper
        if lower == volume:
            break
    if tariff.tiers and lower < volume:
        raise ValueError("volume_outside_tariff")
    return (2 * cents.numerator + cents.denominator) // (2 * cents.denominator)


@dataclass(frozen=True)
class Increment:
    measured: datetime
    delta_ml: int
    delta_cents: int


@dataclass(frozen=True)
class Estimate:
    cycle: Cycle
    tariff: Tariff
    increments: tuple[Increment, ...]
    volume_ml: int
    amount_cents: int
    has_closing_reading: bool


def billing_deltas(points: Iterable[Point], residual_ml: int = 0) -> Iterator[tuple[datetime, int]]:
    """The protected physical baseline may close an unpriced archive remainder."""
    for index, point in enumerate(points):
        yield point.reading.measured, residual_ml if not index and residual_ml else point.delta_ml


def estimate_cycle(
    cycle: Cycle, tariff: Tariff, points: Iterable[Point], zone: ZoneInfo, *, residual_ml: int = 0
) -> Estimate:
    """Use reconciled points in time order. Boundary readings close the earlier cycle."""
    if tariff.effective > cycle.start:
        raise ValueError("tariff_not_effective")
    volume = 0
    amount = tariff.fixed_cents
    increments: list[Increment] = []
    anchored = residual_ml > 0
    closed = False
    for measured, delta_ml in billing_deltas(points, residual_ml):
        day = measured.astimezone(zone).date()
        if day > cycle.end:
            break
        if day <= cycle.start:
            anchored = day == cycle.start
            continue
        if not anchored:
            raise ValueError("missing_cycle_baseline")
        volume += delta_ml
        current = cost_cents(tariff, volume)
        increments.append(Increment(measured, delta_ml, current - amount))
        amount = current
        closed = day == cycle.end
    if not anchored:
        raise ValueError("missing_cycle_baseline")
    return Estimate(cycle, tariff, tuple(increments), volume, amount, closed)
