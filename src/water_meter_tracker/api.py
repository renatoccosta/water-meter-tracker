"""Authenticated manual entry. Revision IDs are immutable edit targets."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from secrets import compare_digest
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from .config import Settings
from .diagnostics import Diagnostics
from .domain import Meter, Reading, Source
from .services import Record, Tracker


def authorize(request: Request) -> Tracker:
    settings: Settings = request.app.state.settings
    token = settings.api_token.get_secret_value()
    if not token.strip():
        raise HTTPException(503, "api_disabled")
    header = request.headers.get("authorization", "")
    if not compare_digest(header.encode(), f"Bearer {token}".encode()):
        raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return request.app.state.tracker


Service = Annotated[Tracker, Depends(authorize)]
Identifier = Annotated[int, Path(gt=0, le=2**63 - 1)]
Label = Annotated[str, Field(min_length=1, max_length=128)]
router = APIRouter(prefix="/api/v1")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("installed", "measured", check_fields=False, mode="before")
    @classmethod
    def timestamp(cls, value: object) -> str:
        if not isinstance(value, str) or "T" not in value:
            raise ValueError("iso_datetime_required")
        return value


class Installation(Input):
    unit: Label
    serial: Label
    channel: Label = "main"
    installed: AwareDatetime


class Measurement(Input):
    measured: AwareDatetime
    volume: str = Field(pattern=r"^[0-9]{1,12}([.][0-9]{1,6})?$")

    @field_validator("measured")
    @classmethod
    def not_future(cls, value: datetime) -> datetime:
        if value > datetime.now(UTC):
            raise ValueError("future_reading")
        return value


class Result(BaseModel):
    revision_id: int
    meter_id: int
    measured: datetime
    received: datetime
    volume: str
    source: Source
    deleted: bool
    prior: int | None


def result(record: Record) -> Result:
    reading = record.reading
    return Result(
        revision_id=record.id,
        meter_id=reading.meter_id,
        measured=reading.measured,
        received=record.received,
        volume=format(reading.volume, "f"),
        source=reading.source,
        deleted=record.deleted,
        prior=record.prior,
    )


def manual(tracker: Tracker, meter_id: int, revision_id: int) -> Record:
    record = tracker.revision(revision_id)
    if record.reading.meter_id != meter_id:
        raise HTTPException(404, "unknown_revision")
    if record.reading.source != Source.MANUAL:
        raise HTTPException(409, "not_manual")
    return record


@router.post("/meters")
def install(body: Installation, tracker: Service) -> Meter:
    return tracker.install(body.unit, body.serial, body.installed, body.channel)


@router.get("/meters")
def meters(unit: str, tracker: Service) -> list[Meter]:
    return tracker.meters(unit)


@router.get("/meters/{meter_id}/readings")
def observations(meter_id: Identifier, tracker: Service, history: bool = False) -> list[Result]:
    rows = tracker.history(meter_id) if history else tracker.observations(meter_id)
    return [result(row) for row in rows]


@router.post("/meters/{meter_id}/readings")
def submit(meter_id: Identifier, body: Measurement, tracker: Service, response: Response) -> Result:
    record, created = tracker.submit_with_status(
        Reading(meter_id, body.measured, Decimal(body.volume), Source.MANUAL)
    )
    response.status_code = 201 if created else 200
    return result(record)


@router.put("/meters/{meter_id}/readings/{revision_id}")
def correct(
    meter_id: Identifier, revision_id: Identifier, body: Measurement, tracker: Service
) -> Result:
    original = manual(tracker, meter_id, revision_id)
    if original.deleted:
        raise HTTPException(409, "deleted_revision")
    updated = replace(original.reading, measured=body.measured, volume=Decimal(body.volume))
    return result(tracker.correct(revision_id, updated))


@router.delete("/meters/{meter_id}/readings/{revision_id}")
def delete(meter_id: Identifier, revision_id: Identifier, tracker: Service) -> Result:
    manual(tracker, meter_id, revision_id)
    return result(tracker.delete(revision_id))


@router.get("/diagnostics")
def diagnostics(request: Request, tracker: Service) -> dict[str, Any]:
    diag: Diagnostics = request.app.state.diagnostics
    return diag.snapshot()


@router.post("/hidroluz/poll", status_code=202)
async def poll_hidroluz(request: Request, tracker: Service) -> dict[str, str]:
    diag: Diagnostics = request.app.state.diagnostics
    if not diag.settings.hidroluz_enabled:
        raise HTTPException(409, "hidroluz_disabled")
    if diag.request.is_set():
        raise HTTPException(409, "poll_in_progress")
    diag.request.set()
    return {"status": "accepted"}
