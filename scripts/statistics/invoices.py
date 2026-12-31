"""Verify helper actions against a fresh SQLite database in the isolated lab."""

from pathlib import Path

import requests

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


def bill(op: str) -> None:
    action("script/wmt_bill", operation=op)


bill("refresh")
bill("load")
assert state("input_text.wmt_bill_amount") == "0,00"
assert "Diferença: −R$ 12,34" in state("input_text.wmt_bill_details")
bill("preview")
assert state("input_text.wmt_bill_amount") == "12,34"
assert len(tracker.get(billing + "invoices", timeout=5).json()) == 1
bill("correct")
rows = tracker.get(billing + "invoices", timeout=5).json()
assert len(rows) == 2 and rows[-1]["amount_cents"] == 1234, rows
tracker.post(
    billing + "cycles", json={"start": "2024-02-02", "end": "2024-02-03"}, timeout=5
).raise_for_status()
bill("refresh")
action("input_select/select_first", entity_id="input_select.wmt_bill_cycle")
bill("load")
action("input_text/set_value", entity_id="input_text.wmt_bill_amount", value="7.055")
bill("create")
assert len(tracker.get(billing + "invoices", timeout=5).json()) == 2
action("input_text/set_value", entity_id="input_text.wmt_bill_amount", value="7.05")
action("input_text/set_value", entity_id="input_text.wmt_bill_month", value="2024-03")
action("input_text/set_value", entity_id="input_text.wmt_bill_due", value="2024-03-10")
action("input_boolean/turn_on", entity_id="input_boolean.wmt_bill_average")
action("input_select/select_last", entity_id="input_select.wmt_bill_cycle")
bill("create")
assert len(tracker.get(billing + "invoices", timeout=5).json()) == 2
action("input_select/select_first", entity_id="input_select.wmt_bill_cycle")
bill("create")
bill("create")
rows = tracker.get(billing + "invoices", timeout=5).json()
assert len(rows) == 3, rows
assert rows[0]["amount_cents"] == 705 and rows[0]["average"]
assert rows[0]["competence"] == "2024-03-01" and rows[0]["due"] == "2024-03-10"
print("Invoice preview, correction, selection guard and registration OK")
