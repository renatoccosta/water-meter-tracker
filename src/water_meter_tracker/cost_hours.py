"""Rebuild sparse cost hours from current evidence, never from previous sums."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, datetime
from zoneinfo import ZoneInfo

from .allocation import Allocation, UnresolvedCost, allocate_closed, allocate_open
from .billing import CostSource, Cycle
from .billing_store import BillingStore
from .domain import utc
from .pricing import billing_deltas
from .services import Tracker


@dataclass(frozen=True)
class CostHour:
    start: datetime
    delta_cents: int
    total_cents: int


def hourly_costs(allocations: Iterable[Allocation]) -> tuple[CostHour, ...]:
    buckets: dict[datetime, int] = {}
    for allocation in allocations:
        for share in allocation.shares:
            if type(share.cents) is not int or share.cents < 0:
                raise ValueError("invalid_cost_share")
            start = utc(share.at).replace(minute=0, second=0, microsecond=0)
            buckets[start] = buckets.get(start, 0) + share.cents
    total = 0
    hours: list[CostHour] = []
    for start, delta in sorted(buckets.items()):
        total += delta
        hours.append(CostHour(start, delta, total))
    return tuple(hours)


def calendar_totals(
    hours: Iterable[CostHour], zone: ZoneInfo
) -> tuple[dict[date, int], dict[int, int]]:
    """Consumption months (first day) and years, in cents."""
    months: dict[date, int] = {}
    years: dict[int, int] = {}
    for hour in hours:
        month = hour.start.astimezone(zone).date().replace(day=1)
        months[month] = months.get(month, 0) + hour.delta_cents
        years[month.year] = years.get(month.year, 0) + hour.delta_cents
    return months, years


def rebuild_cost_hours(
    store: BillingStore,
    zone: ZoneInfo,
    *,
    open_cycle: Cycle | None = None,
    through: date | None = None,
) -> tuple[CostHour, ...]:
    """Rebuild all registered cycles plus an optional provisional period."""
    cycles = store.cycles()
    archived = store.archive_costs()
    for key, (hour, _, estimated) in archived.items():
        end = cycles[key].end
        if hour.astimezone(zone).date() != end:
            raise UnresolvedCost("archive_timezone_mismatch")
        if estimated:
            following = [c for c in cycles.values() if c.start >= end]
            if open_cycle:
                following.append(open_cycle)
            if following and min(c.start for c in following) != end:
                raise UnresolvedCost("cycle_gap")
    if through is not None:
        if open_cycle is not None:
            raise ValueError("conflicting_periods")
        start = None
        for cycle in cycles.values():
            if cycle.start <= through:
                if start is not None and cycle.start > start:
                    raise UnresolvedCost("cycle_gap")
                start = cycle.end if cycle.end <= through else cycle.start
        cycles = {k: c for k, c in cycles.items() if c.end <= through}
        if (
            start
            and start < through
            and any(
                start < point.reading.measured.astimezone(zone).date() <= through
                for point in Tracker(store.engine).points(*store.stream)
            )
        ):
            open_cycle = Cycle(start, through)
    allocations: list[Allocation] = []
    for key, cycle in cycles.items():
        result = store.reconcile(key, zone)
        if key in archived:
            if result.source == CostSource.ESTIMATE:
                raise UnresolvedCost("missing_amount")
            hour, ml, _ = archived[key]
            allocations.append(
                allocate_closed(
                    replace(result, estimate=None), closing_at=hour, reliable_volumes=[(hour, ml)]
                )
            )
            continue
        if result.estimate is not None or result.source is None:
            allocations.append(allocate_closed(result))
            continue

        # A document can be usable even when tariff pricing failed.
        volumes: list[tuple[datetime, int]] = []
        points, residual = store.pricing_inputs(cycle, zone)
        anchored = residual > 0
        closure = None
        for at, delta in billing_deltas(points, residual):
            day = at.astimezone(zone).date()
            if day == cycle.start:
                anchored = True
            if cycle.start < day <= cycle.end and anchored:
                volumes.append((at, delta))
            if day == cycle.end:
                closure = at
        tariff = store.tariff_at(cycle.start)
        allocations.append(
            allocate_closed(
                result,
                closing_at=closure,
                reliable_volumes=volumes,
                fixed_cents=tariff.fixed_cents if tariff else None,
            )
        )
    if open_cycle:
        if any(c.end > open_cycle.start for c in cycles.values()):
            raise ValueError("overlapping_open_cycle")
        allocations.append(allocate_open(store.estimate_period(open_cycle, zone)))
    return hourly_costs(allocations)
