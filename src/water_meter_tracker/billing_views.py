"""Read models shared by financial clients."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from .billing import Charge, CostSource, Cycle, Tariff
from .billing_store import BillingStore
from .reconciliation import Reconciliation


@dataclass(frozen=True)
class CycleView:
    id: int
    cycle: Cycle
    evidence: Reconciliation
    source: CostSource | None
    amount_cents: int | None
    ambiguous: bool
    invoice_minus_provider_cents: int | None
    selected_minus_estimate_cents: int | None
    awaiting_invoice: bool


@dataclass(frozen=True)
class OpenEstimate:
    start: date
    volume_ml: int
    amount_cents: int


@dataclass(frozen=True)
class Summary:
    unit: str
    channel: str
    currency: str
    as_of: date
    tariff: Tariff | None
    current: OpenEstimate | None
    current_error: str | None
    tier: int | None
    rate_brl: Decimal | None
    remaining_m3: Decimal | None
    last_closed: CycleView | None
    latest_provider: Charge | None
    latest_invoice: Charge | None
    awaiting_invoice: list[int]
    discrepancies: list[int]
    conflicts: list[int]
    unmatched: tuple[Charge, ...]


@dataclass(frozen=True)
class Billing:
    store: BillingStore
    zone: ZoneInfo
    today: date

    def detail(self, key: int) -> CycleView:
        cycle = self.store.cycles().get(key)
        if cycle is None:
            raise LookupError("unknown_cycle")
        r = self.store.reconcile(key, self.zone)
        return CycleView(
            key,
            cycle,
            r,
            r.source,
            r.amount_cents,
            r.ambiguous,
            r.invoice_minus_provider,
            r.selected_minus_estimate,
            cycle.end <= self.today and not r.invoices,
        )

    def closed(self) -> list[CycleView]:
        return [self.detail(k) for k, c in self.store.cycles().items() if c.end <= self.today]

    def summary(self) -> Summary:
        return self._summary(self.closed())

    def costs(self) -> Costs:
        closed = self.closed()
        s = self._summary(closed)
        return Costs(
            s.as_of,
            s.current,
            s.current_error,
            s.tier,
            s.rate_brl,
            s.remaining_m3,
            [cost_row(v) for v in reversed(closed[-12:])],
            BillingAlerts(
                [v.id for v in closed if len(v.evidence.providers) == 1],
                s.discrepancies,
                s.awaiting_invoice,
                s.tariff is None or s.current_error == "missing_tariff",
                s.current.start if s.current else None,
                s.tier,
            ),
        )

    def _summary(self, closed: list[CycleView]) -> Summary:
        last = closed[-1] if closed else None
        start = next(
            (c.start for c in self.store.cycles().values() if c.start <= self.today < c.end),
            last.cycle.end if last else None,
        )
        current = None
        error = None
        tier = None
        rate = None
        remaining = None
        if start is None:
            error = "missing_cycle"
        else:
            try:
                # Tomorrow is an exclusive tariff boundary, never a persisted cycle.
                estimate = self.store.estimate_period(
                    Cycle(start, self.today + timedelta(days=1)), self.zone
                )
                current = OpenEstimate(start, estimate.volume_ml, estimate.amount_cents)
            except ValueError as exc:
                if str(exc) not in {
                    "missing_tariff",
                    "mid_cycle_tariff_change",
                    "volume_outside_tariff",
                    "missing_cycle_baseline",
                    "invalid_archive_handoff",
                }:
                    raise
                error = str(exc)
            else:
                volume = Decimal(estimate.volume_ml).scaleb(-6)
                for i, band in enumerate(estimate.tariff.tiers, 1):
                    if band.upper_m3 is None or volume < band.upper_m3:
                        tier = i
                        rate = band.rate_brl
                        if band.upper_m3 is not None:
                            remaining = band.upper_m3 - volume
                        break
        return Summary(
            *self.store.stream,
            "BRL",
            self.today,
            self.store.tariff_at(self.today),
            current,
            error,
            tier,
            rate,
            remaining,
            last,
            next(
                (
                    v.evidence.providers[0]
                    for v in reversed(closed)
                    if len(v.evidence.providers) == 1
                ),
                None,
            ),
            next(
                (v.evidence.invoices[0] for v in reversed(closed) if len(v.evidence.invoices) == 1),
                None,
            ),
            [v.id for v in closed if v.awaiting_invoice],
            [v.id for v in closed if v.invoice_minus_provider_cents],
            [v.id for v in closed if v.ambiguous],
            self.store.current_charges(None),
        )


@dataclass(frozen=True)
class CostRow:
    end: date
    start: date
    volume_ml: int | None
    estimate_cents: int | None
    provider_cents: int | None
    invoice_cents: int | None
    selected_cents: int | None
    source: CostSource | None
    difference_cents: int | None
    status: str
    average: bool


def cost_row(view: CycleView) -> CostRow:
    r = view.evidence
    estimate = r.estimate
    complete = estimate if estimate and estimate.has_closing_reading else None
    invoice = next(iter(r.invoices)) if len(r.invoices) == 1 else None
    provider = next(iter(r.providers)) if len(r.providers) == 1 else None
    if view.ambiguous:
        status = "conflict"
    elif view.invoice_minus_provider_cents:
        status = "discrepancy"
    elif invoice:
        status = "billed"
    elif view.source == CostSource.ESTIMATE and not complete:
        status = "partial"
    elif view.source is None:
        status = "unknown"
    else:
        status = "awaiting_invoice"
    return CostRow(
        view.cycle.end,
        view.cycle.start,
        complete.volume_ml if complete else None,
        complete.amount_cents if complete else None,
        provider.amount_cents if provider else None,
        invoice.amount_cents if invoice else None,
        view.amount_cents,
        view.source,
        view.invoice_minus_provider_cents,
        status,
        invoice.average if invoice else False,
    )


@dataclass(frozen=True)
class BillingAlerts:
    provider_cycles: list[int]
    discrepancies: list[int]
    awaiting_invoice: list[int]
    missing_tariff: bool
    cycle_start: date | None
    tier: int | None


@dataclass(frozen=True)
class Costs:
    as_of: date
    current: OpenEstimate | None
    current_error: str | None
    tier: int | None
    rate_brl: Decimal | None
    remaining_m3: Decimal | None
    history: list[CostRow]
    alerts: BillingAlerts


@dataclass(frozen=True)
class TariffOverview:
    as_of: date
    active: Tariff | None
    history: list[Tariff]
