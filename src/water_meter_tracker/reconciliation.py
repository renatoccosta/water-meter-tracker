"""Reconcile current individual charges without mutating evidence."""

from dataclasses import dataclass

from .billing import Charge, CostSource
from .pricing import Estimate


@dataclass(frozen=True)
class Reconciliation:
    cycle_id: int
    estimate: Estimate | None
    estimate_error: str | None
    invoices: tuple[Charge, ...]
    providers: tuple[Charge, ...]

    @property
    def source(self) -> CostSource | None:
        if self.invoices:
            return CostSource.INVOICE if len(self.invoices) == 1 else None
        if self.providers:
            return CostSource.PROVIDER if len(self.providers) == 1 else None
        return CostSource.ESTIMATE if self.estimate else None

    @property
    def amount_cents(self) -> int | None:
        if self.source == CostSource.INVOICE:
            return self.invoices[0].amount_cents
        if self.source == CostSource.PROVIDER:
            return self.providers[0].amount_cents
        if self.source == CostSource.ESTIMATE and self.estimate:
            return self.estimate.amount_cents
        return None

    @property
    def ambiguous(self) -> bool:
        return len(self.invoices) > 1 or len(self.providers) > 1

    @property
    def invoice_minus_provider(self) -> int | None:
        if len(self.invoices) == len(self.providers) == 1:
            return self.invoices[0].amount_cents - self.providers[0].amount_cents
        return None

    @property
    def selected_minus_estimate(self) -> int | None:
        if (
            self.estimate
            and self.estimate.has_closing_reading
            and self.source in (CostSource.PROVIDER, CostSource.INVOICE)
            and self.amount_cents is not None
        ):
            return self.amount_cents - self.estimate.amount_cents
        return None
