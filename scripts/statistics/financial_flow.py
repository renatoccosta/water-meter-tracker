"""Compare real HTTP, HA REST sensor, MQTT entities and notices in the synthetic lab."""

import asyncio
import sys
from decimal import Decimal
from pathlib import Path

import aiohttp


async def main() -> None:
    phase = sys.argv[1]
    invoice, provider, delta = {
        "initial": (0, None, None),
        "provider": (0, 1234, -1234),
        "registered": (705, None, None),
    }[phase]
    token = Path("/config/admin").read_text()
    async with aiohttp.ClientSession() as client:
        async with client.get(
            "http://127.0.0.1:18081/api/v1/billing/costs",
            headers={"Authorization": "Bearer disposable-lab-only"},
        ) as reply:
            reply.raise_for_status()
            costs = await reply.json()
    row = costs["history"][0]
    assert row["selected_cents"] == row["invoice_cents"] == invoice
    assert row["source"] == "invoice" and row["provider_cents"] == provider
    assert row["difference_cents"] == delta
    if phase == "registered":
        assert row["average"] and costs["history"][1]["difference_cents"] == 0
    async with (
        aiohttp.ClientSession(
            "http://127.0.0.1:8123", headers={"Authorization": "Bearer " + token}
        ) as ha,
        ha.ws_connect("/api/websocket") as ws,
    ):
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        async with ha.post(
            "/api/services/homeassistant/update_entity", json={"entity_id": "sensor.wmt_costs"}
        ) as response:
            response.raise_for_status()
        for seq in range(1, 46):
            async with ha.get("/api/states") as response:
                states = {s["entity_id"]: s for s in await response.json()}

            def sensor(name: str, snapshot=states) -> str:
                return snapshot.get("sensor.water_meter_tracker_" + name, {}).get(
                    "state", "unknown"
                )

            attrs = states["sensor.wmt_costs"]["attributes"]
            await ws.send_json({"id": seq, "type": "persistent_notification/get"})
            notices = {n["notification_id"] for n in (await ws.receive_json())["result"]}
            amount = sensor("last_closed_cycle_cost")
            if (
                attrs.get("history") == costs["history"]
                and sensor("last_closed_cycle_source") == "invoice"
                and amount not in ("unknown", "unavailable")
                and Decimal(amount) * 100 == invoice
                and sensor("billing_discrepancies") == str(int(delta is not None))
                and ("wmt_discrepancy" in notices) == (delta is not None)
                and ("wmt_provider_charge" in notices) == (phase != "initial")
                and "wmt_pending" not in notices
            ):
                assert (
                    "state_class"
                    not in states["sensor.water_meter_tracker_last_closed_cycle_cost"]["attributes"]
                )
                print(f"{phase}: billing API, dashboard, MQTT and notifications agree")
                return
            await asyncio.sleep(1)
        raise AssertionError(
            (
                phase,
                amount,
                sensor("last_closed_cycle_source"),
                sensor("billing_discrepancies"),
                attrs.get("history") == costs["history"],
                notices,
            )
        )


asyncio.run(asyncio.wait_for(main(), timeout=65))
