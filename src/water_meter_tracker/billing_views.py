"""Read models shared by financial clients."""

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
        closed = self.closed()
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
