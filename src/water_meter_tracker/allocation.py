"""Individual cost attribution before hourly aggregation (ADR 0016)."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .billing import CostSource
from .domain import utc
from .pricing import Estimate
from .reconciliation import Reconciliation


class UnresolvedCost(ValueError):
    """No safe financial attribution. Never substitute a zero amount."""


@dataclass(frozen=True)
class Share:
    at: datetime
    cents: int
    basis: Literal["tariff", "volume", "fixed", "closure"]


@dataclass(frozen=True)
class Allocation:
    source: CostSource
    shares: tuple[Share, ...]
    average: bool = False

    @property
    def total_cents(self) -> int:
        return sum(s.cents for s in self.shares)


def _nonnegative(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid_allocation_quantity")
    return value


def _split(
    target: int, weights: list[tuple[datetime, int]], basis: Literal["tariff", "volume"]
) -> list[Share]:
    """Weights arrive in UTC order. Stable sorting breaks remainder ties by time."""
    total = sum(weight for _, weight in weights)
    parts = [divmod(target * weight, total) for _, weight in weights]
    residual = target - sum(base for base, _ in parts)
    order = sorted(range(len(parts)), key=lambda i: -parts[i][1])
    winners = set(order[:residual])
    return [Share(at, parts[i][0] + int(i in winners), basis) for i, (at, _) in enumerate(weights)]


def allocate_open(estimate: Estimate) -> Allocation:
    """Provisional actual-to-date variable increments only; fixed fee is deferred."""
    shares = tuple(
        sorted(
            (
                Share(utc(i.measured), _nonnegative(i.delta_cents), "tariff")
                for i in estimate.increments
            ),
            key=lambda s: s.at,
        )
    )
    return Allocation(CostSource.ESTIMATE, shares)


def allocate_closed(
    result: Reconciliation,
    *,
    closing_at: datetime | None = None,
    reliable_volumes: Iterable[tuple[datetime, int]] = (),
    fixed_cents: int | None = None,
) -> Allocation:
    """Use confirmed cycle-local (interval end, mL) pairs when pricing is unavailable."""
    source, amount = result.source, result.amount_cents
    if source is None or amount is None:
        raise UnresolvedCost("ambiguous_charge" if result.ambiguous else "missing_amount")
    estimate = result.estimate
    complete = estimate if estimate and estimate.has_closing_reading else None
    if source == CostSource.ESTIMATE and not complete:
        raise UnresolvedCost("incomplete_estimate")
    average = source == CostSource.INVOICE and result.invoices[0].average
    nominal = estimate.tariff.fixed_cents if estimate else 0
    fixed = nominal if fixed_cents is None else _nonnegative(fixed_cents)
    if amount == 0:
        fixed = 0
    if fixed > amount:
        raise UnresolvedCost("uncertain_fixed_fee")

    weights: list[tuple[datetime, int]] = []
    basis: Literal["tariff", "volume"] = "tariff"
    if complete:
        weights = sorted(
            (utc(i.measured), _nonnegative(i.delta_cents)) for i in complete.increments
        )
        if weights and closing_at is None:
            closing_at = weights[-1][0]
        reliable_volumes = ((i.measured, i.delta_ml) for i in complete.increments)
    if not any(weight for _, weight in weights):
        basis = "volume"
        weights = sorted((utc(at), _nonnegative(ml)) for at, ml in reliable_volumes)
    if closing_at is None:
        raise UnresolvedCost("missing_closure")
    close = utc(closing_at)
    if weights and weights[-1][0] > close:
        raise ValueError("interval_after_closure")
    if len({at for at, _ in weights}) != len(weights):
        raise ValueError("duplicate_interval")
    if not any(weight for _, weight in weights):
        return Allocation(source, (Share(close, amount, "closure"),), average)
    shares = _split(amount - fixed, weights, basis)
    if fixed:
        shares.append(Share(close, fixed, "fixed"))
    return Allocation(source, tuple(shares), average)
