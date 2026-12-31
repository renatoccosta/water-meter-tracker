"""Authenticated financial interface. No HA dependencies."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .api import Identifier, Label, Service
from .billing import Charge, CostSource, Cycle, Tariff, Tier
from .billing_store import BillingStore
from .billing_views import Billing, Costs, CycleView, Summary, TariffOverview
from .config import Settings

router = APIRouter(prefix="/api/v1/billing")
Amount = Annotated[int, Field(strict=True, ge=0, lt=2**63)]
Key = Annotated[int, Field(strict=True, gt=0, lt=2**63)]
Number = Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,12})?$")]


def context(
    request: Request, tracker: Service, unit: Label | None = None, channel: Label | None = None
) -> Billing:
    settings: Settings = request.app.state.settings
    zone = ZoneInfo(settings.timezone)
    return Billing(
        BillingStore(tracker.engine, unit or settings.unit, channel or settings.channel),
        zone,
        datetime.now(zone).date(),
    )


Client = Annotated[Billing, Depends(context)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Band(Body):
    upper_m3: Number | None
    rate_brl: Number


class Plan(Body):
    name: Label
    effective: date
    fixed_cents: Amount
    tiers: list[Band]


class Period(Body):
    start: date
    end: date


class Invoice(Body):
    reference: Label
    amount_cents: Amount
    cycle_id: Key | None = None
    competence: date | None = None
    due: date | None = None
    average: StrictBool = False


@router.get("/summary")
def summary(client: Client) -> Summary:
    return client.summary()


@router.get("/pending")
def pending(client: Client) -> dict[str, list[int] | tuple[Charge, ...]]:
    s = client.summary()
    return dict(
        awaiting_invoice=s.awaiting_invoice,
        discrepancies=s.discrepancies,
        conflicts=s.conflicts,
        unmatched=s.unmatched,
    )


@router.get("/tariffs")
def tariffs(client: Client) -> list[Tariff]:
    return client.store.tariffs()


@router.post("/tariffs")
def add_tariff(client: Client, body: Plan) -> Tariff:
    plan = Tariff(
        body.name,
        body.effective,
        body.fixed_cents,
        tuple(
            Tier(Decimal(t.upper_m3) if t.upper_m3 else None, Decimal(t.rate_brl))
            for t in body.tiers
        ),
    )
    try:
        client.store.add_tariff(plan)
    except ValueError as exc:
        raise HTTPException(409, "tariff_conflict") from exc
    return plan


@router.get("/cycles")
def cycles(client: Client) -> list[CycleView]:
    return [client.detail(key) for key in reversed(client.store.cycles())]


@router.post("/cycles")
def add_cycle(client: Client, body: Period) -> CycleView:
    cycle = Cycle(body.start, body.end)
    try:
        key = client.store.add_cycle(cycle)
    except ValueError as exc:
        raise HTTPException(409, "cycle_overlap") from exc
    return client.detail(key)


@router.get("/cycles/{cycle_id}")
def detail(client: Client, cycle_id: Identifier) -> CycleView:
    return client.detail(cycle_id)


@router.get("/cycles/{cycle_id}/preview")
def preview(client: Client, cycle_id: Identifier) -> Charge:
    rows = client.detail(cycle_id).evidence.providers
    if not rows:
        raise HTTPException(404, "missing_provider_charge")
    if len(rows) > 1:
        raise HTTPException(409, "ambiguous_provider")
    return next(iter(rows))


@router.get("/invoices")
def invoices(client: Client) -> list[Charge]:
    return client.store.invoices()


def save(client: Client, body: Invoice, revision: int) -> Charge:
    if body.cycle_id is not None and body.cycle_id not in client.store.cycles():
        raise HTTPException(404, "unknown_cycle")
    item = Charge(
        CostSource.INVOICE,
        body.reference,
        revision,
        body.amount_cents,
        body.cycle_id,
        body.competence,
        body.due,
        body.average,
    )
    try:
        client.store.record(item)
    except ValueError as exc:
        raise HTTPException(409, "invoice_revision_conflict") from exc
    return item


@router.post("/invoices")
def register(client: Client, body: Invoice) -> Charge:
    return save(client, body, 1)


@router.put("/invoices/{revision}")
def correct(client: Client, body: Invoice, revision: Identifier) -> Charge:
    if revision < 2:
        raise HTTPException(422, "correction_requires_new_revision")
    return save(client, body, revision)


@router.get("/providers/history")
def provider_history(client: Client, reference: str) -> list[Charge]:
    return client.store.history(CostSource.PROVIDER, reference)


@router.get("/costs")
def costs(client: Client) -> Costs:
    return client.costs()


@router.get("/tariffs/overview")
def tariff_overview(client: Client) -> TariffOverview:
    history = client.store.tariffs()[::-1]
    active = client.store.tariff_at(client.today)
    return TariffOverview(client.today, active, history)
