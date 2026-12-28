"""Independent output workers owned by the application lifespan."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from threading import Event

from ..config import Settings
from ..services import Tracker
from . import hidroluz, home_assistant, mqtt


async def _statistics(tracker: Tracker, settings: Settings) -> None:
    delay = 1
    while True:
        try:
            await home_assistant.synchronize(tracker, settings)
        except Exception as error:
            logging.getLogger(__name__).warning(
                "Statistics retry in %ss (%s)", delay, type(error).__name__
            )
            await asyncio.sleep(delay)
            delay = min(60, delay * 2)
        else:
            delay = 1
            await asyncio.sleep(settings.sync_seconds)


@asynccontextmanager
async def workers(tracker: Tracker, settings: Settings) -> AsyncGenerator[None]:
    stop = Event()
    async with asyncio.TaskGroup() as tasks:
        if settings.mqtt_enabled:
            tasks.create_task(asyncio.to_thread(mqtt.run, tracker, settings, stop))
        provider = (
            tasks.create_task(hidroluz.run(tracker, settings))
            if settings.hidroluz_enabled
            else None
        )
        stats = tasks.create_task(_statistics(tracker, settings)) if settings.ha_enabled else None
        try:
            yield
        finally:
            stop.set()
            if provider:
                provider.cancel()
            if stats:
                stats.cancel()
