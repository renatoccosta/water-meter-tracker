"""Run the packaged clients on the disposable lab loopback network."""

import asyncio
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from paho.mqtt import subscribe
from pydantic import SecretStr

from water_meter_tracker.config import Settings
from water_meter_tracker.consumption import Usage, archive
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.integrations import workers
from water_meter_tracker.integrations.home_assistant import synchronize
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


async def retained(topic: str) -> bytes:
    msg = await asyncio.wait_for(
        asyncio.to_thread(subscribe.simple, topic, hostname="127.0.0.1"), timeout=10
    )
    return msg.payload


async def main() -> None:
    settings = Settings(
        unit="lab",
        ha_enabled=True,
        ha_url="ws://127.0.0.1:8123/api/websocket",
        ha_token=SecretStr(sys.stdin.read()),
        mqtt_enabled=True,
        mqtt_host="127.0.0.1",
        sync_seconds=5,
    )
    engine = open_database(Path("/tmp/lab.sqlite3"))
    tracker = Tracker(engine)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    meter = tracker.install("lab", "synthetic", start)
    first = Reading(meter.id, start, Decimal("74.224"), Source.MANUAL)
    tracker.submit(first)
    tracker.submit(replace(first, measured=start + timedelta(hours=2), volume=Decimal("76.800")))
    await synchronize(tracker, settings)
    middle = tracker.submit(
        replace(first, measured=start + timedelta(hours=1), volume=Decimal("75"))
    )
    await synchronize(tracker, settings)
    corrected = tracker.correct(middle.id, replace(middle.reading, volume=Decimal("75.123456")))
    await synchronize(tracker, settings)
    tracker.delete(corrected.id)
    await synchronize(tracker, settings)
    await synchronize(tracker, settings)
    print("Recorder fractional correction, neutralization and replay OK")
    archive(
        engine,
        [
            Usage(
                "fixture",
                (start + timedelta(hours=i)).isoformat(),
                f"01.01.2024 0{i}:00",
                "UTC",
                "m³",
                str(delta),
                delta * 1_000_000,
            )
            for i, delta in enumerate([0, 3, 2])
        ],
    )
    anchor = start + timedelta(hours=2)
    other = tracker.install("bridge", "fixture", anchor)
    tracker.bind_archive("fixture", Reading(other.id, anchor, Decimal("10"), Source.HISTORICAL))
    tracker.submit(Reading(other.id, anchor + timedelta(hours=1), Decimal("11.500"), Source.MANUAL))
    bridge = settings.model_copy(
        update={"unit": "bridge", "water_statistic_id": "water_meter_tracker:bridge"}
    )
    await synchronize(tracker, bridge)
    await synchronize(tracker, bridge)
    print("Archive sum-only hours and physical handoff OK")
    prefix = settings.mqtt_prefix
    async with workers(tracker, settings):
        assert await retained(prefix + "availability") == b"online"
        assert json.loads(await retained(prefix + "state"))["value"] == "76.800000"
        diagnostic = json.loads(await retained(prefix + "diagnostics"))
        assert diagnostic["mqtt_status"] == "OK" and diagnostic["hidroluz_status"] == "DISABLED"
        stale = json.loads(await retained("homeassistant/binary_sensor/+/reading_stale/config"))
        assert stale["entity_category"] == "diagnostic"
        config = json.loads(await retained("homeassistant/sensor/+/value/config"))
        assert config["state_topic"] == prefix + "state" and "state_class" not in config
    assert await retained(prefix + "availability") == b"offline"
    print("MQTT retained state, Discovery and shutdown OK")
    engine.dispose()


asyncio.run(main())
