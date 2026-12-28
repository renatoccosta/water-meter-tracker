"""Verify helper actions against a fresh SQLite database in the isolated lab."""

from pathlib import Path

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


tracker.post(
    meters,
    json={"unit": "lab", "serial": "sample", "installed": "2023-01-01T00:00:00Z"},
    timeout=5,
).raise_for_status()
action("input_datetime/set_datetime", entity_id="input_datetime.wmt_measured",
       datetime="2024-01-01 10:30:00")
for operation, revision, volume in [("create", "1", "74,224"), ("correct", "2", "75.000")]:
    action("input_text/set_value", entity_id="input_text.wmt_volume", value=volume)
    action("script/wmt_submit", operation=operation)
    rows = tracker.get(readings, timeout=5).json()
    assert len(rows) == 1 and rows[0]["volume"] == volume.replace(",", "."), rows
    assert rows[0]["measured"] == "2024-01-01T13:30:00Z"
    action("input_text/set_value", entity_id="input_text.wmt_revision", value=revision)
action("script/wmt_submit", operation="create")
assert len(tracker.get(readings + "?history=true", timeout=5).json()) == 2
action("script/wmt_submit", operation="delete")
assert tracker.get(readings, timeout=5).json() == []
assert len(tracker.get(readings+"?history=true", timeout=5).json()) == 3
print("Manual entry, local time, correction and deletion OK")
