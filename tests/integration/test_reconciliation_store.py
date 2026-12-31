from dataclasses import replace
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.billing import Charge, CostSource, Cycle
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.persistence import open_database


def test_relink_and_unlink(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "billing.db")
    store = BillingStore(engine, "A", "main")
    zone = ZoneInfo("UTC")
    a, b, c = (date(2025, m, 1) for m in (1, 2, 3))
    first = store.add_cycle(Cycle(a, b))
    second = store.add_cycle(Cycle(b, c))
    result = store.reconcile(first, zone)
    assert result.amount_cents is None and result.estimate_error == "missing_tariff"
    provider = Charge(CostSource.PROVIDER, "p", 1, 150, first)
    invoice = Charge(CostSource.INVOICE, "i", 1, 0, average=True)
    store.record(provider)
    store.record(invoice)
    assert store.current_charges(None) == (invoice,)
    assert store.reconcile(first, zone).amount_cents == 150
    linked = replace(invoice, cycle_id=first, revision=2)
    store.record(linked)
    store.record(linked)
    result = store.reconcile(first, zone)
    assert result.source == CostSource.INVOICE and result.amount_cents == 0
    assert result.invoice_minus_provider == -150
    assert result.invoices == (linked,)
    store.record(replace(linked, revision=3, cycle_id=second, amount_cents=90))
    assert store.reconcile(first, zone).source == CostSource.PROVIDER
    assert store.reconcile(second, zone).amount_cents == 90
    store.record(replace(invoice, revision=4))
    assert store.reconcile(second, zone).amount_cents is None
    assert len(store.history(invoice.source, "i")) == 4
    with pytest.raises(ValueError, match="unknown_cycle"):
        BillingStore(engine, "B", "main").reconcile(first, zone)
    engine.dispose()
