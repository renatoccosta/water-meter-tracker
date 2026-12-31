import json
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

from water_meter_tracker.billing import Charge, CostSource, Cycle
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.billing_views import Billing
from water_meter_tracker.config import Settings
from water_meter_tracker.integrations.mqtt import financial_discovery, financial_state
from water_meter_tracker.persistence import open_database


def test_financial_sensors(tmp_path: Path) -> None:
    settings = Settings(unit="test", mqtt_prefix="test/water/")
    configs = [json.loads(v) for v in financial_discovery(settings).values()]
    engine = open_database(tmp_path / "test.db")
    store = BillingStore(engine, "test", "main")
    a, b, c = (date(2025, m, 1) for m in (1, 2, 3))
    billing = Billing(store, ZoneInfo("UTC"), c)
    empty = json.loads(financial_state(billing.summary()))
    assert len(configs) == len(empty) == 13
    assert empty["selected_cost"] is None and empty["tariff_status"] == "missing"
    for config in configs:
        assert "state_class" not in config
        assert config["state_topic"] == "test/water/billing"
        assert config["availability_topic"] == "test/water/availability"
        assert any("value_json." + key + " " in config["value_template"] for key in empty)
    first = store.add_cycle(Cycle(a, b))
    second = store.add_cycle(Cycle(b, c))
    store.record(Charge(CostSource.INVOICE, "private", 1, 0, first))
    store.record(Charge(CostSource.PROVIDER, "private", 1, 101, first))
    store.record(Charge(CostSource.PROVIDER, "new", 1, 1209, second))
    payload = financial_state(billing.summary())
    assert "private" not in payload
    state = json.loads(payload)
    assert state["selected_cost"] == state["provider_cost"] == "12.09"
    assert state["invoice_cost"] == "0.00" and state["cost_source"] == "provider"
    assert state["pending_invoices"] == state["billing_discrepancies"] == 1
    engine.dispose()
