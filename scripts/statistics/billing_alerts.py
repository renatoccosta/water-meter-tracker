"""Exercise financial automations only inside the disposable HA instance."""

import asyncio
from pathlib import Path

import aiohttp


async def main() -> None:
    token = Path("/config/admin").read_text()
    async with (
        aiohttp.ClientSession(
            "http://127.0.0.1:8123", headers={"Authorization": "Bearer " + token}
        ) as client,
        client.ws_connect("/api/websocket") as ws,
    ):
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": token})
        assert (await ws.receive_json())["type"] == "auth_ok"
        seq = 0

        async def notices():
            nonlocal seq
            seq += 1
            await ws.send_json({"id": seq, "type": "persistent_notification/get"})
            return {n["notification_id"] for n in (await ws.receive_json())["result"]}

        async def update(path, data):
            async with client.post("/api/" + path, json=data) as result:
                result.raise_for_status()
            await asyncio.sleep(0.5)

        sensor = "states/sensor.wmt_costs"
        toggle = {"entity_id": "input_boolean.wmt_invoice_reminders"}
        attrs = dict(
            provider_cycles=[1],
            discrepancies=[],
            awaiting_invoice=[2],
            missing_tariff=False,
            cycle_start="2024-02-01",
            tier=1,
        )

        async def push():
            await update(sensor, {"state": "2024-02-10", "attributes": {"alerts": attrs}})

        await update(sensor, {"state": "unavailable"})
        for key in ("wmt_provider_charge", "wmt_tier"):
            await update("services/persistent_notification/dismiss", {"notification_id": key})
        await push()
        assert not {"wmt_pending", "wmt_provider_charge", "wmt_tier"} & await notices()
        attrs.update(provider_cycles=[1, 2], discrepancies=[1], missing_tariff=True, tier=2)
        await push()
        expected = {"wmt_provider_charge", "wmt_discrepancy", "wmt_missing_tariff", "wmt_tier"}
        actual = await notices()
        assert expected <= actual, expected - actual
        assert "wmt_pending" not in actual
        await update("services/input_boolean/turn_on", toggle)
        assert "wmt_pending" in await notices()
        await update("services/input_boolean/turn_off", toggle)
        assert "wmt_pending" not in await notices()
        await update("services/input_boolean/turn_on", toggle)
        await update(
            "services/persistent_notification/dismiss", {"notification_id": "wmt_provider_charge"}
        )
        attrs.update(
            discrepancies=[],
            missing_tariff=False,
            cycle_start="2024-03-01",
            tier=1,
            awaiting_invoice=[],
        )
        await push()
        assert not (expected | {"wmt_pending"}) & await notices()
        print("Financial alerts, opt-in, replay suppression and resolution OK")


asyncio.run(main())
