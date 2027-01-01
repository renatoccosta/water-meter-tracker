"""Independent output workers owned by the application lifespan."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from threading import Event

from ..config import Settings
from ..diagnostics import Diagnostics
from ..services import Tracker
from . import hidroluz, home_assistant, mqtt


async def _statistics(tracker: Tracker, settings: Settings, diag: Diagnostics) -> None:
    delay = 1
    while True:
        try:
            diag.start("home_assistant")
            hour = await home_assistant.synchronize(tracker, settings)
            await asyncio.to_thread(diag.finish, "home_assistant", verified=hour)
        except Exception as error:
            code = "authentication_failed" if isinstance(error, PermissionError) else "sync_failed"
            await asyncio.to_thread(diag.finish, "home_assistant", code)
            logging.getLogger(__name__).warning(
                "Statistics retry in %ss (%s)", delay, type(error).__name__
            )
            await asyncio.sleep(delay)
            delay = min(60, delay * 2)
        else:
            delay = 1
            await asyncio.sleep(settings.sync_seconds)


def _cost_error(error: Exception) -> str:
    if isinstance(error, PermissionError):
        return "authentication_failed"
    if isinstance(error, (ValueError, RuntimeError)) and str(error) in {
        "ambiguous_charge",
        "missing_amount",
        "incomplete_estimate",
        "missing_closure",
        "uncertain_fixed_fee",
        "cycle_gap",
        "missing_tariff",
        "mid_cycle_tariff_change",
        "missing_cycle_baseline",
        "invalid_archive_handoff",
        "volume_outside_tariff",
        "statistic_already_bound",
        "statistics_verification_failed",
        "superseded_cost_revision",
        "recorder_request_failed",
    }:
        return str(error)
    return "sync_failed"


async def _costs(tracker: Tracker, settings: Settings, diag: Diagnostics) -> None:
    delay = 1
    while True:
        diag.start("costs")
        try:
            hour = await home_assistant.synchronize_costs(tracker, settings)
        except Exception as error:
            code = _cost_error(error)
            await asyncio.to_thread(diag.finish, "costs", code)
            wait = settings.sync_seconds if isinstance(error, ValueError) else delay
            logging.getLogger(__name__).warning("Cost sync retry in %ss (%s)", wait, code)
            await asyncio.sleep(wait)
            delay = min(60, delay * 2)
        else:
            await asyncio.to_thread(diag.finish, "costs", verified=hour)
            delay = 1
            await asyncio.sleep(settings.sync_seconds)


@asynccontextmanager
async def workers(tracker: Tracker, settings: Settings) -> AsyncGenerator[Diagnostics]:
    diag = await asyncio.to_thread(Diagnostics, tracker, settings)
    stop = Event()
    async with asyncio.TaskGroup() as tasks:
        if settings.mqtt_enabled:
            tasks.create_task(asyncio.to_thread(mqtt.run, tracker, settings, stop, diag))
        provider = (
            tasks.create_task(hidroluz.run(tracker, settings, diag))
            if settings.hidroluz_enabled
            else None
        )
        stats = (
            tasks.create_task(_statistics(tracker, settings, diag)) if settings.ha_enabled else None
        )
        costs = (
            tasks.create_task(_costs(tracker, settings, diag)) if settings.cost_enabled else None
        )
        try:
            yield diag
        finally:
            stop.set()
            if provider:
                provider.cancel()
            if costs:
                costs.cancel()
            if stats:
                stats.cancel()
