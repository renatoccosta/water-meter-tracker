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


async def _costs(tracker: Tracker, settings: Settings) -> None:
    while True:
        try:
            await home_assistant.synchronize_costs(tracker, settings)
        except Exception as error:
            logging.getLogger(__name__).warning("Cost sync failed (%s)", type(error).__name__)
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
        costs = tasks.create_task(_costs(tracker, settings)) if settings.cost_enabled else None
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
