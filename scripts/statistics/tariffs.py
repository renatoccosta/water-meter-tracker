"""Verify helper actions against a fresh SQLite database in the isolated lab."""

from pathlib import Path
from time import sleep

import requests
import yaml

ha = requests.Session()
ha.headers["Authorization"] = "Bearer " + Path("/config/admin").read_text()
tracker = requests.Session()
tracker.headers["Authorization"] = "Bearer disposable-lab-only"


def action(service: str, **data: str) -> None:
    response = ha.post("http://127.0.0.1:8123/api/services/" + service, json=data, timeout=20)
    response.raise_for_status()


billing = "http://127.0.0.1:18081/api/v1/billing/"


def state(entity: str) -> str:
    return ha.get("http://127.0.0.1:8123/api/states/" + entity, timeout=5).json()["state"]


plans = billing + "tariffs"
action("script/wmt_plan_copy")
assert state("input_text.wmt_plan_name") == "Lab"
assert state("input_text.wmt_plan_fixed") == "1,50"
assert state("input_text.wmt_rate_one") == "2,00"
assert state("input_text.wmt_plan_date") == ""


def fill(field: str, value: str) -> None:
    action("input_text/set_value", entity_id="input_text.wmt_" + field, value=value)


fill("plan_date", "2024-03-01")
fill("rate_two", "3,012345")
fill("limit_two", "9")
action("script/wmt_plan_register")
assert len(tracker.get(plans, timeout=5).json()) == 1
fill("limit_two", "")
action("script/wmt_plan_register")
action("script/wmt_plan_register")
versions = tracker.get(plans, timeout=5).json()
assert len(versions) == 2, versions
assert versions[-1]["tiers"][1] == {"upper_m3": None, "rate_brl": "3.012345"}
fill("plan_fixed", "8,00")
action("script/wmt_plan_register")
assert tracker.get(plans, timeout=5).json() == versions
print("Copy, validation, exact rates, replay and conflicting date OK")

three = {
    "name": "Three",
    "effective": "2024-04-01",
    "fixed_cents": 0,
    "tiers": [{"upper_m3": limit, "rate_brl": "3.05"} for limit in ("5", "10", None)],
}
for date in ("2024-04-01", "2999-01-01"):
    tracker.post(plans, json={**three, "effective": date}, timeout=5).raise_for_status()
fill("plan_name", "Keep me")
action("script/wmt_plan_copy")
assert state("input_text.wmt_plan_name") == "Keep me"
action("homeassistant/update_entity", entity_id="sensor.wmt_tariffs")
for _ in range(30):
    sensor = ha.get("http://127.0.0.1:8123/api/states/sensor.wmt_tariffs", timeout=5).json()
    if len(sensor["attributes"].get("history", [])) == 4:
        break
    sleep(1)
cards = yaml.safe_load(Path("/config/tariffs.yaml").read_text())["cards"]


def render(i: int) -> str:
    response = ha.post(
        "http://127.0.0.1:8123/api/template", json={"template": cards[i]["content"]}, timeout=10
    )
    assert response.ok, response.text
    return response.text


active = render(0)
history = render(-1)
assert "3ª" in active and "01/04/2024" in active and "2999" not in active, active
assert "agendada" in history and "01/01/2999" in history and "3,012345" in history, history
print("HA tariff rendering, scheduled version and multi-tier copy guard OK")
