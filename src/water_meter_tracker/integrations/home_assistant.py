"""Rebuild and verify external hourly statistics over the HA WebSocket API."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import simplejson
from pydantic import BaseModel, ConfigDict, SecretStr
from websockets.asyncio.client import ClientConnection, connect

from ..billing_store import BillingStore
from ..config import Settings
from ..cost_checkpoints import confirm_cost, prepare_costs
from ..domain import Hour
from ..persistence import remember_hours
from ..services import Tracker


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    token: SecretStr


def access_token(settings: Settings) -> SecretStr:
    token = settings.ha_token
    if settings.ha_credentials_file:
        token = Credentials.model_validate_json(
            Path(settings.ha_credentials_file).read_bytes()
        ).token
    if not token.get_secret_value().strip():
        raise ValueError("empty_ha_token")
    return token


def projection(current: list[Hour], known: set[datetime]) -> list[Hour]:
    """Neutralize obsolete hours without deleting a remote series."""
    actual = {hour.start: hour for hour in current}
    state: int | None = 0
    total = 0
    result: list[Hour] = []
    for start in sorted(known | actual.keys()):
        if start in actual:
            state = actual[start].state_ml
            total = actual[start].total_ml
        result.append(Hour(start, state, total))
    return result


def _snapshot(tracker: Tracker, settings: Settings) -> list[Hour]:
    current = tracker.statistics(settings.unit, settings.channel)
    target = settings.ha_url + "|" + settings.water_statistic_id
    known = remember_hours(
        tracker.engine, target, settings.unit, settings.channel, [h.start for h in current]
    )
    return projection(current, known)


class DirectConnection(connect):
    """Never forward an administrator token to a redirect destination."""

    def process_redirect(self, exc: Exception) -> Exception:
        return exc


@dataclass(frozen=True)
class Sample:
    start: datetime
    state: Decimal | None
    total: Decimal


class Recorder:
    def __init__(self, socket: ClientConnection, statistic_id: str):
        self.socket = socket
        self.statistic_id = statistic_id
        self.sequence = 0

    async def receive(self) -> dict[str, Any]:
        raw = await asyncio.wait_for(self.socket.recv(), timeout=10)
        return json.loads(raw, parse_float=Decimal)

    async def call(self, command: str, **params: Any) -> Any:
        self.sequence += 1
        message = {"id": self.sequence, "type": command, **params}
        await self.socket.send(simplejson.dumps(message, use_decimal=True))
        response = await self.receive()
        if (
            response.get("type") != "result"
            or response.get("id") != self.sequence
            or not response.get("success")
        ):
            raise RuntimeError("recorder_request_failed")
        return response["result"]

    async def missing(self, hours: list[Sample]) -> list[Sample]:
        data = await self.call(
            "recorder/statistics_during_period",
            statistic_ids=[self.statistic_id],
            period="hour",
            types=["state", "sum"],
            start_time=hours[0].start.isoformat(),
            end_time=(hours[-1].start + timedelta(hours=1)).isoformat(),
        )
        remote = {
            row["start"]: (row.get("state"), row.get("sum"))
            for row in data.get(self.statistic_id, [])
        }
        return [
            h for h in hours if remote.get(int(h.start.timestamp()) * 1000) != (h.state, h.total)
        ]

    async def sync(self, hours: list[Sample], *, cost: bool = False) -> None:
        missing = await self.missing(hours)
        if not missing:
            return
        await self.call(
            "recorder/import_statistics",
            metadata={
                "statistic_id": self.statistic_id,
                "source": "water_meter_tracker",
                "name": "Water cost" if cost else "Water consumption",
                "unit_class": None if cost else "volume",
                "unit_of_measurement": "BRL" if cost else "m³",
                "has_sum": True,
                "mean_type": 0,
            },
            stats=[
                {
                    "start": h.start.isoformat(),
                    **({"state": h.state} if h.state is not None else {}),
                    "sum": h.total,
                }
                for h in missing
            ],
        )
        for _ in range(5):
            await asyncio.sleep(0.4)
            if not await self.missing(hours):
                return
        raise RuntimeError("statistics_verification_failed")


@asynccontextmanager
async def connection(settings: Settings, statistic_id: str) -> AsyncGenerator[Recorder]:
    token = await asyncio.to_thread(access_token, settings)
    # websockets debug frames include the authentication message.
    logger = logging.getLogger(__name__ + ".transport")
    logger.setLevel(logging.WARNING)
    async with DirectConnection(
        settings.ha_url, proxy=None, open_timeout=8, close_timeout=2, logger=logger
    ) as socket:
        recorder = Recorder(socket, statistic_id)
        if (await recorder.receive()).get("type") != "auth_required":
            raise RuntimeError("unexpected_handshake")
        await socket.send(json.dumps({"type": "auth", "access_token": token.get_secret_value()}))
        if (await recorder.receive()).get("type") != "auth_ok":
            raise PermissionError("authentication_failed")
        yield recorder


async def synchronize(tracker: Tracker, settings: Settings) -> datetime | None:
    hours = await asyncio.to_thread(_snapshot, tracker, settings)
    if not hours:
        return None
    async with connection(settings, settings.water_statistic_id) as recorder:
        for index in range(0, len(hours), 168):
            await recorder.sync(
                [
                    Sample(
                        h.start,
                        None if h.state_ml is None else Decimal(h.state_ml).scaleb(-6),
                        Decimal(h.total_ml).scaleb(-6),
                    )
                    for h in hours[index : index + 168]
                ]
            )
    return hours[-1].start


async def synchronize_costs(tracker: Tracker, settings: Settings) -> datetime | None:
    if not settings.cost_enabled:
        return None
    zone = ZoneInfo(settings.timezone)
    store = BillingStore(tracker.engine, settings.unit, settings.channel)
    pending = await asyncio.to_thread(
        prepare_costs,
        store,
        settings.cost_statistic_id,
        zone,
        endpoint=settings.ha_url,
        through=datetime.now(zone).date(),
    )
    if not pending:
        return None
    async with connection(settings, settings.cost_statistic_id) as recorder:
        for index in range(0, len(pending), 168):
            batch = pending[index : index + 168]
            samples: list[Sample] = []
            for item in batch:
                amount = Decimal(item.hour.total_cents).scaleb(-2)
                samples.append(Sample(item.hour.start, amount, amount))
            await recorder.sync(samples, cost=True)
            for item in batch:
                if not await asyncio.to_thread(confirm_cost, tracker.engine, item):
                    raise RuntimeError("superseded_cost_revision")
    return pending[-1].hour.start
