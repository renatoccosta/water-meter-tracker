"""Verify helper actions against a fresh SQLite database in the isolated lab."""

import asyncio
from pathlib import Path
from time import time

import aiohttp
import requests

ha = requests.Session()
ha.headers["Authorization"] = "Bearer " + Path("/config/admin").read_text()
tracker = requests.Session()
tracker.headers["Authorization"] = "Bearer disposable-lab-only"
meters = "http://127.0.0.1:18081/api/v1/meters"
readings = meters + "/1/readings"


def action(service: str, **data: str) -> None:
    response = ha.post("http://127.0.0.1:8123/api/services/" + service, json=data, timeout=20)
    response.raise_for_status()


async def check_dashboard() -> None:
    async with aiohttp.ClientSession() as client:
        async with client.ws_connect("http://127.0.0.1:8123/api/websocket") as ws:
            assert (await ws.receive_json())["type"] == "auth_required"
            await ws.send_json({"type": "auth", "access_token": Path("/config/admin").read_text()})
            assert (await ws.receive_json())["type"] == "auth_ok"
            await ws.send_json({"id": 1, "type": "lovelace/config", "url_path": "water-meter"})
            config = (await ws.receive_json())["result"]
            diagnostics = config["views"][1]["cards"][0]["cards"]
            assert diagnostics[2]["tap_action"]["perform_action"] == "script.wmt_poll"
            cards = config["views"][0]["cards"][0]["cards"]
            buttons = [button for card in cards for button in card.get("cards", [])]
            actions = [button["tap_action"] for button in buttons]
            assert actions[0]["perform_action"] == "script.wmt_now"
            assert [a["data"]["operation"] for a in actions[1:]] == [
                "create",
                "list",
                "correct",
                "delete",
            ]
            assert all("confirmation" in actions[i] for i in (1, 3, 4))


asyncio.run(asyncio.wait_for(check_dashboard(), timeout=15))
tracker.post(
    meters,
    json={"unit": "lab", "serial": "sample", "installed": "2023-01-01T00:00:00Z"},
    timeout=5,
).raise_for_status()
action("script/wmt_poll")
poll = ha.post(
    "http://127.0.0.1:8123/api/services/rest_command/wmt_poll?return_response", json={}, timeout=10
).json()["service_response"]
assert poll["status"] == 409 and poll["content"]["detail"] == "hidroluz_disabled"
action("script/wmt_now")
helper = ha.get("http://127.0.0.1:8123/api/states/input_datetime.wmt_measured", timeout=5)
assert abs(helper.json()["attributes"]["timestamp"] - time()) < 15
action("script/wmt_submit", operation="list")
action(
    "input_datetime/set_datetime",
    entity_id="input_datetime.wmt_measured",
    datetime="2024-01-01 10:30:00",
)
for operation, revision, volume in [("create", "1", "74,224"), ("correct", "2", "75.000")]:
    action("input_text/set_value", entity_id="input_text.wmt_volume", value=volume)
    action("script/wmt_submit", operation=operation)
    action("script/wmt_submit", operation="list")
    rows = tracker.get(readings, timeout=5).json()
    reply = ha.post(
        "http://127.0.0.1:8123/api/services/rest_command/wmt_list?return_response",
        json={},
        timeout=10,
    ).json()["service_response"]
    assert reply["status"] == 200 and reply["content"] == rows
    assert len(rows) == 1 and rows[0]["volume"] == volume.replace(",", "."), rows
    assert rows[0]["measured"] == "2024-01-01T13:30:00Z"
    action("input_text/set_value", entity_id="input_text.wmt_revision", value=revision)
action("script/wmt_submit", operation="create")
assert len(tracker.get(readings + "?history=true", timeout=5).json()) == 2
action("script/wmt_submit", operation="delete")
assert tracker.get(readings, timeout=5).json() == []
assert len(tracker.get(readings + "?history=true", timeout=5).json()) == 3
print("Dashboard, current time, list, manual entry, local time, correction and deletion OK")
