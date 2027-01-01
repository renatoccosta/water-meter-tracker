"""Operational results are independent of readings and delivery checkpoints."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Lock
from typing import Any

from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .domain import Point
from .services import Tracker


class Result(BaseModel):
    status: str = "PENDING"
    last_attempt: datetime | None = None
    last_success: datetime | None = None
    last_error: str | None = None
    consecutive_failures: int = 0
    last_import: datetime | None = None
    added: int | None = None
    conflicts: int | None = None
    continuous_flow: bool | None = None
    last_verified_hour: datetime | None = None


class Diagnostics:
    def __init__(self, tracker: Tracker, settings: Settings):
        self.tracker = tracker
        self.settings = settings
        self.started = datetime.now(UTC)
        self.lock = Lock()
        self.request = asyncio.Event()
        self.next_poll: datetime | None = None
        self.retry_at: datetime | None = None
        self.enabled = {
            "hidroluz": settings.hidroluz_enabled,
            "home_assistant": settings.ha_enabled,
            "mqtt": settings.mqtt_enabled,
            "costs": settings.cost_enabled,
        }
        self.cost_target = settings.ha_url + "|" + settings.cost_statistic_id
        self.cost_key = "costs:" + sha256(self.cost_target.encode()).hexdigest()
        self.results = {key: Result() for key in self.enabled}
        self.unsaved: set[str] = set()
        with tracker.engine.connect() as db:
            for key, payload in db.exec_driver_sql(
                "SELECT integration,result FROM diagnostics WHERE unit=? AND channel=?",
                (settings.unit, settings.channel),
            ):
                if key == self.cost_key:
                    key = "costs"
                if key in self.results:
                    result = Result.model_validate_json(payload)
                    if key != "hidroluz" and result.status != "ERROR":
                        result.status = "PENDING"
                    self.results[key] = result

    def start(self, name: str) -> None:
        with self.lock:
            result = self.results[name]
            # Keep an existing fault visible until a retry actually succeeds.
            if result.status != "ERROR":
                result.status = "RUNNING"
            result.last_attempt = datetime.now(UTC)

    def finish(
        self,
        name: str,
        error: str | None = None,
        *,
        added: int | None = None,
        conflicts: int | None = None,
        flow: bool | None = None,
        verified: datetime | None = None,
        warning: bool = False,
    ) -> None:
        now = datetime.now(UTC)
        with self.lock:
            result = self.results[name]
            result.last_error = error
            if error:
                result.status = "ERROR"
                result.consecutive_failures += 1
            elif name == "costs" and verified is None:
                # An idle pass isn't a new remote verification.
                result.status = "OK" if result.last_success else "PENDING"
                result.consecutive_failures = 0
            elif name == "home_assistant" and verified is None:
                # An empty projection never contacted the external API.
                result.status = "PENDING"
            else:
                result.status = "WARNING" if conflicts or warning else "OK"
                result.consecutive_failures = 0
                result.last_success = now
                if added is not None:
                    result.added = added
                    result.conflicts = conflicts
                    result.continuous_flow = flow
                    if added:
                        result.last_import = now
                if verified:
                    result.last_verified_hour = verified
            payload = result.model_dump_json()
        try:
            with self.tracker.engine.begin() as db:
                db.exec_driver_sql(
                    "INSERT INTO diagnostics VALUES (?,?,?,?) "
                    "ON CONFLICT(unit,channel,integration) DO UPDATE SET result=excluded.result",
                    (
                        self.settings.unit,
                        self.settings.channel,
                        self.cost_key if name == "costs" else name,
                        payload,
                    ),
                )
        except SQLAlchemyError:
            logging.getLogger(__name__).warning("Cannot checkpoint %s diagnostics", name)
            with self.lock:
                self.unsaved.add(name)
        else:
            with self.lock:
                self.unsaved.discard(name)

    def snapshot(
        self, now: datetime | None = None, *, points: list[Point] | None = None
    ) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        s = self.settings
        if points is None:
            points = self.tracker.points(s.unit, s.channel) if s.unit else []
        latest = points[-1].reading.measured if points else None
        age = now - latest if latest else None
        stale = age >= timedelta(days=s.reading_stale_days) if age is not None else None
        with self.lock:
            integrations: dict[str, dict[str, Any]] = {}
            for name, enabled in self.enabled.items():
                integrations[name] = (
                    self.results[name].model_dump(mode="json")
                    if enabled
                    else {"status": "DISABLED"}
                )
            saved = not self.unsaved
        if s.cost_enabled:
            costs = integrations["costs"]
            try:
                with self.tracker.engine.connect() as db:
                    count, oldest, latest = db.exec_driver_sql(
                        """
                        SELECT count(*) FILTER (WHERE verified<revision),
                            min(start) FILTER (WHERE verified<revision),
                            max(start) FILTER (WHERE verified=revision)
                        FROM cost_hours JOIN statistics_targets USING(target)
                        WHERE target=? AND unit=? AND channel=? AND kind='cost'
                    """,
                        (self.cost_target, s.unit, s.channel),
                    ).one()
                costs.update(
                    pending_hours=count, oldest_pending_hour=oldest, last_verified_hour=latest
                )
                if count and costs["status"] == "OK":
                    costs["status"] = "PENDING"
            except SQLAlchemyError:
                costs.update(status="ERROR", last_error="checkpoint_unavailable")
        provider = integrations["hidroluz"]
        next_poll, retry_at = self.next_poll, self.retry_at
        provider["next_poll"] = next_poll.isoformat() if next_poll else None
        provider["retry_at"] = retry_at.isoformat() if retry_at else None
        integrations["mqtt"]["connected"] = integrations["mqtt"]["status"] == "OK"
        statuses = {item["status"] for item in integrations.values()}
        if s.unit and (stale is not False or provider.get("continuous_flow")) or not saved:
            statuses.add("WARNING")
        return {
            "version": "0.2.0",
            "started_at": self.started.isoformat(),
            "status": next(
                (x for x in ("ERROR", "WARNING", "PENDING", "RUNNING") if x in statuses), "OK"
            ),
            "checkpoint_saved": saved,
            "reading_age_days": age.days if age is not None else None,
            "reading_stale": stale,
            "stale_after_days": s.reading_stale_days,
            "integrations": integrations,
        }
