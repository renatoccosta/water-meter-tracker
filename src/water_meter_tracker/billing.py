"""Billing uses local calendar dates, exact tier rates and whole BRL cents."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum


class CostSource(StrEnum):
    ESTIMATE = "estimate"
    PROVIDER = "provider"
    INVOICE = "invoice"


def _decimal(value: object) -> None:
    if not isinstance(value, Decimal) or not value.is_finite() or value < 0:
        raise ValueError("invalid_decimal")


def _cents(amount: int) -> None:
    if type(amount) is not int or not 0 <= amount < 2**63:
        raise ValueError("invalid_cents")


@dataclass(frozen=True)
class Tier:
    upper_m3: Decimal | None
    rate_brl: Decimal

    def __post_init__(self) -> None:
        _decimal(self.rate_brl)
        if self.upper_m3 is not None:
            _decimal(self.upper_m3)


@dataclass(frozen=True)
class Tariff:
    name: str
    effective: date
    fixed_cents: int
    tiers: tuple[Tier, ...]

    def __post_init__(self) -> None:
        _cents(self.fixed_cents)
        if not self.name.strip() or type(self.effective) is not date:
            raise ValueError("invalid_tariff")
        lower: Decimal | None = Decimal(0)
        for tier in self.tiers:
            if lower is None or (tier.upper_m3 is not None and tier.upper_m3 <= lower):
                raise ValueError("invalid_tier_order")
            lower = tier.upper_m3


@dataclass(frozen=True)
class Cycle:
    start: date
    end: date

    def __post_init__(self) -> None:
        if type(self.start) is not date or type(self.end) is not date or self.start >= self.end:
            raise ValueError("invalid_cycle")


@dataclass(frozen=True)
class Charge:
    source: CostSource
    reference: str
    revision: int
    amount_cents: int
    cycle_id: int | None = None
    competence: date | None = None
    due: date | None = None
    average: bool = False

    def __post_init__(self) -> None:
        _cents(self.amount_cents)
        if not self.reference.strip() or type(self.revision) is not int or self.revision < 1:
            raise ValueError("invalid_reference")
        if self.competence is not None and (
            type(self.competence) is not date or self.competence.day != 1
        ):
            raise ValueError("invalid_competence")
        if self.due is not None and type(self.due) is not date:
            raise ValueError("invalid_due_date")
        if self.source == CostSource.ESTIMATE and self.cycle_id is None:
            raise ValueError("missing_cycle")
