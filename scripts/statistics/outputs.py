"""Run the packaged clients on the disposable lab loopback network."""

import asyncio
import json
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
from paho.mqtt import subscribe
from pydantic import SecretStr

from water_meter_tracker.billing import Charge, CostSource, Cycle
from water_meter_tracker.billing_store import BillingStore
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
    store = BillingStore(engine, "lab", "main")
    key = store.add_cycle(Cycle((start - timedelta(days=30)).date(), start.date()))
    store.record(Charge(CostSource.INVOICE, "fixture", 1, 0, key))
    ha = httpx.AsyncClient(
        base_url="http://127.0.0.1:8123/api/",
        headers={"Authorization": "Bearer " + settings.ha_token.get_secret_value()},
        timeout=30,
    )
    flow = "config/config_entries/flow"
    init = (await ha.post(flow, json={"handler": "mqtt"})).raise_for_status().json()
    entry = (
        (
            await ha.post(
                flow + "/" + init["flow_id"],
                json={
                    "broker": "127.0.0.1",
                    "port": 1883,
                    "protocol": "5",
                    "other_settings": {
                        "set_ca_cert": "off",
                        "set_client_cert": False,
                        "transport": "tcp",
                    },
                },
            )
        )
        .raise_for_status()
        .json()
    )
    assert entry["type"] == "create_entry", entry.get("errors")
    prefix = settings.mqtt_prefix
    async with workers(tracker, settings):
        assert await retained(prefix + "availability") == b"online"
        assert json.loads(await retained(prefix + "state"))["value"] == "76.800000"
        diagnostic = json.loads(await retained(prefix + "diagnostics"))
        assert diagnostic["mqtt_status"] == "OK" and diagnostic["hidroluz_status"] == "DISABLED"
        billing = json.loads(await retained(prefix + "billing"))
        assert billing["selected_cost"] == "0.00" and billing["provider_cost"] is None
        expected = {
            "current_cycle_consumption",
            "current_cycle_estimate",
            "marginal_rate",
            "current_tariff_tier",
            "remaining_tier_volume",
            "last_provider_cost",
            "last_invoice_cost",
            "last_closed_cycle_cost",
            "last_closed_cycle_source",
            "pending_invoices",
            "billing_discrepancies",
            "billing_conflicts",
            "tariff_status",
        }
        for _ in range(30):
            states = (await ha.get("states")).raise_for_status().json()
            sensors = {
                s["entity_id"].removeprefix("sensor.water_meter_tracker_"): s
                for s in states
                if s["entity_id"].startswith("sensor.water_meter_tracker_")
            }
            if expected <= sensors.keys() and sensors.get("last_closed_cycle_cost", {}).get(
                "state"
            ) in ("0", "0.0", "0.00"):
                break
            await asyncio.sleep(1)
        assert Decimal(sensors["last_closed_cycle_cost"]["state"]) == 0
        assert sensors["last_provider_cost"]["state"] == "unknown"
        assert not expected - sensors.keys(), expected - sensors.keys()
        assert all("state_class" not in sensors[key]["attributes"] for key in expected)
        await ha.aclose()
        print("HA financial discovery, zero and unknown OK")
        stale = json.loads(await retained("homeassistant/binary_sensor/+/reading_stale/config"))
        assert stale["entity_category"] == "diagnostic"
        config = json.loads(await retained("homeassistant/sensor/+/value/config"))
        assert config["state_topic"] == prefix + "state" and "state_class" not in config
    assert await retained(prefix + "availability") == b"offline"
    print("MQTT retained state, Discovery and shutdown OK")
    engine.dispose()


asyncio.run(main())
