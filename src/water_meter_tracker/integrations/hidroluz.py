"""Read the authenticated Hidroluz detail tables, never the chart data."""

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, SecretStr

from ..config import Settings
from ..diagnostics import Diagnostics
from ..domain import Conflict, Reading, Source
from ..services import PENDING_SERIAL, Tracker

_LOG = logging.getLogger(__name__)
_PORTAL = "https://www.hidroluzportal.com.br/Controle?cmd=logar"
_ZONE = ZoneInfo("America/Sao_Paulo")


class Credentials(BaseModel):
    login: SecretStr
    senha: SecretStr


class PortalError(ValueError):
    """A sanitized reason without response, request or account details."""


class _Details(HTMLParser):
    """Some portal rows have no closing tr tag."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.headers: list[str] = []
        self.cells: list[str] = []
        self.parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.headers = []
        elif tag == "tr":
            self.finish_row()
        elif tag in {"th", "td"}:
            self.parts = []

    def handle_data(self, data: str) -> None:
        if self.parts is not None:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"td", "th"} and self.parts is not None:
            value = " ".join("".join(self.parts).split())
            self.parts = None
            if tag == "th":
                self.headers.append(value)
            else:
                self.cells.append(value)
        elif tag in {"tbody", "tr", "table"}:
            self.finish_row()

    def finish_row(self) -> None:
        if self.cells and self.headers[3:6] == ["Indice Anterior", "Indice Atual", "Consumo"]:
            if len(self.cells) != 7 or self.headers[6:] != ["Fluxo Contínuo"]:
                raise PortalError("unexpected_columns")
            self.rows.append(self.cells)
        self.cells = []


def _volume(value: str) -> Decimal:
    match = re.fullmatch(r"([0-9]{1,12}(?:[.,][0-9]{1,6})?)\s*m³", value)
    if not match:
        raise PortalError("invalid_volume")
    return Decimal(match[1].replace(",", "."))


@dataclass(frozen=True)
class Period:
    serial: str
    start: date
    end: date
    previous: Decimal
    current: Decimal
    consumption: Decimal
    continuous: bool

    def observation(self, meter_id: int) -> Reading:
        return Reading(
            meter_id,
            datetime.combine(self.end, time(12), tzinfo=_ZONE),
            self.current,
            Source.PROVIDER,
            adapter="hidroluz",
            external_id=self.end.isoformat(),
            estimated=True,
            metadata=json.dumps(
                {
                    "period_start": self.start.isoformat(),
                    "previous_m3": str(self.previous),
                    "consumption_m3": str(self.consumption),
                    "continuous_flow": self.continuous,
                },
                sort_keys=True,
            ),
        )


def parse(html: str) -> list[Period]:
    parser = _Details()
    parser.feed(html)
    parser.close()
    periods: dict[tuple[str, date], Period] = {}
    for interval, _, serial, before, after, usage, flow in parser.rows:
        try:
            start, end = (
                datetime.strptime(part, "%Y-%m-%d" if "-" in part else "%d/%m/%y").date()
                for part in interval.split(" a ")
            )
        except ValueError:
            raise PortalError("invalid_period") from None
        if not serial or start >= end or flow not in {"SIM", "NÃO"}:
            raise PortalError("invalid_detail")
        item = Period(
            serial, start, end, _volume(before), _volume(after), _volume(usage), flow == "SIM"
        )
        if item.current - item.previous != item.consumption:
            raise PortalError("inconsistent_indices")
        key = (serial, end)
        if key in periods and (
            periods[key] != item or str(periods[key].current) != str(item.current)
        ):
            raise PortalError("ambiguous_period")
        periods[key] = item
    if not periods:
        raise PortalError("no_details_or_login_rejected")
    return sorted(periods.values(), key=lambda item: item.end)


async def fetch(path: Path, transport: httpx.AsyncBaseTransport | None = None) -> list[Period]:
    credentials = Credentials.model_validate_json(await asyncio.to_thread(path.read_bytes))
    login = credentials.login.get_secret_value()
    password = credentials.senha.get_secret_value()
    if not login.strip() or not password:
        raise PortalError("missing_credentials")
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=20
    ) as client:
        response = await client.post(_PORTAL, data={"login": login, "senha": password})
        response.raise_for_status()
        return parse(response.text)


@dataclass
class Outcome:
    added: int = 0
    repeated: int = 0
    skipped: int = 0
    conflicts: int = 0


def ingest(tracker: Tracker, settings: Settings, periods: list[Period]) -> Outcome:
    meters = [
        m
        for m in tracker.meters(settings.unit)
        if m.channel == settings.channel and m.retired is None
    ]
    if len(meters) != 1:
        raise PortalError("active_meter_required")
    meter = meters[0]
    serials = {period.serial for period in periods}
    if not serials:
        raise PortalError("serial_not_found")
    if meter.serial == PENDING_SERIAL:
        if len(serials) != 1:
            raise PortalError("multiple_serials_require_confirmation")
        try:
            meter = tracker.bind_serial(meter.id, next(iter(serials)))
        except Conflict as error:
            raise PortalError(str(error)) from None
        _LOG.info("Hidroluz serial associated with provisional installation")
    matches = [p for p in periods if p.serial == meter.serial]
    if not matches:
        raise PortalError("serial_not_found: possible meter change requires review")
    if max(p.end for p in matches) < max(p.end for p in periods):
        _LOG.warning("Hidroluz newer period for another serial: review possible meter change")
    outcome = Outcome()
    for period in matches:
        item = period.observation(meter.id)
        if item.measured < meter.installed or item.measured > datetime.now(UTC):
            outcome.skipped += 1
            continue
        try:
            _, created = tracker.submit_with_status(item)
        except Conflict as error:
            outcome.conflicts += 1
            _LOG.warning("Hidroluz conflict: %s", error)
        else:
            if created:
                outcome.added += 1
                if period.continuous:
                    _LOG.warning("Hidroluz continuous flow reported")
            else:
                outcome.repeated += 1
    return outcome


def next_slot(now: datetime, settings: Settings) -> datetime:
    """First future local slot. Use the first fold and normalize spring gaps forward."""
    zone = ZoneInfo(settings.timezone)
    day = now.astimezone(zone).date()
    clock = time.fromisoformat(settings.hidroluz_schedule)
    candidate = datetime.combine(day, clock, zone).astimezone(UTC)
    if candidate <= now:
        candidate = datetime.combine(day + timedelta(days=1), clock, zone).astimezone(UTC)
    return candidate


async def poll(tracker: Tracker, settings: Settings, diag: Diagnostics) -> bool:
    """Return whether a transient failure allows a retry."""
    diag.start("hidroluz")
    retry = False
    try:
        periods = await fetch(Path(settings.hidroluz_credentials_file))
        outcome = await asyncio.to_thread(ingest, tracker, settings, periods)
        meters = await asyncio.to_thread(tracker.meters, settings.unit)
        serial = next(m.serial for m in meters if m.channel == settings.channel and not m.retired)
        latest = max((p for p in periods if p.serial == serial), key=lambda p: p.end)
        await asyncio.to_thread(
            diag.finish,
            "hidroluz",
            added=outcome.added,
            conflicts=outcome.conflicts,
            flow=latest.continuous,
            warning=any(p.end > latest.end for p in periods),
        )
        return False
    except httpx.TransportError:
        reason = "network_error"
        retry = True
    except httpx.HTTPStatusError as exc:
        retry = exc.response.status_code >= 500
        reason = "authentication_failed" if exc.response.status_code in (401, 403) else "http_error"
    except PortalError as exc:
        code = str(exc).split(":")[0]
        reason = (
            code
            if code
            in {
                "no_details_or_login_rejected",
                "serial_not_found",
                "active_meter_required",
                "multiple_serials_require_confirmation",
                "missing_credentials",
            }
            else "invalid_portal_data"
        )
    except (OSError, ValueError):
        reason = "invalid_credentials_file"
    except Exception:
        reason = "processing_failed"
    _LOG.warning("Hidroluz poll failed: %s", reason)
    await asyncio.to_thread(diag.finish, "hidroluz", reason)
    return retry


async def run(tracker: Tracker, settings: Settings, diag: Diagnostics) -> None:
    delays = (900, 1800, 3600, 21600)
    failures = 0
    diag.next_poll = next_slot(datetime.now(UTC), settings)
    while True:
        now = datetime.now(UTC)
        due = min(diag.next_poll, diag.retry_at or diag.next_poll)
        if not diag.request.is_set() and now < due:
            try:
                await asyncio.wait_for(diag.request.wait(), min((due - now).total_seconds(), 60))
            except TimeoutError:
                pass
            continue
        diag.request.set()
        diag.retry_at = None
        if now >= diag.next_poll:
            diag.next_poll = next_slot(now, settings)
        retry = await poll(tracker, settings, diag)
        now = datetime.now(UTC)
        if now >= diag.next_poll:
            diag.next_poll = next_slot(now, settings)
        if retry:
            candidate = now + timedelta(seconds=delays[min(failures, len(delays) - 1)])
            if candidate < diag.next_poll:
                diag.retry_at = candidate
            failures += 1
        else:
            failures = 0
        diag.request.clear()
