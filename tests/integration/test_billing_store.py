from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.persistence import open_database


def test_billing(tmp_path: Path) -> None:
    path = tmp_path / "test.db"
    engine = open_database(path)
    store = BillingStore(engine, "A", "main")
    other = BillingStore(engine, "A", "second")
    a, b, c = (date(2024, m, 10) for m in (1, 2, 3))
    plan = Tariff("sample", b, 123, (Tier(D("10"), D("1.23456789")), Tier(None, D("7"))))
    store.add_tariff(plan)
    store.add_tariff(plan)
    assert store.tariff_at(a) is None
    assert other.tariff_at(b) is None
    store.add_tariff(Tariff("flat", a, 300, ()))
    assert store.tariff_at(a) == Tariff("flat", a, 300, ())
    with pytest.raises(ValueError, match="tariff_conflict"):
        store.add_tariff(replace(plan, fixed_cents=0))
    key = store.add_cycle(Cycle(a, b))
    assert store.add_cycle(Cycle(a, b)) == key
    store.add_cycle(Cycle(b, c))
    with pytest.raises(ValueError, match="overlap"):
        store.add_cycle(Cycle(a, c))
    first = Charge(CostSource.INVOICE, "doc", 1, 0, None, date(2024, 3, 1), c, True)
    second = replace(first, revision=2, amount_cents=100, cycle_id=key)
    store.record(first)
    store.record(second)
    store.record(first)
    with pytest.raises(ValueError, match="conflict"):
        store.record(replace(first, amount_cents=1))
    with pytest.raises(ValueError, match="gap"):
        store.record(replace(first, revision=4))
    with pytest.raises(IntegrityError):
        other.record(replace(first, cycle_id=key))
    for source in (CostSource.PROVIDER, CostSource.ESTIMATE):
        store.record(replace(first, source=source, cycle_id=key))
    engine.dispose()
    engine = open_database(path)
    store = BillingStore(engine, "A", "main")
    assert store.tariff_at(c) == plan
    assert store.cycles()[key] == Cycle(a, b)
    assert store.history(first.source, "doc") == [first, second]
    engine.dispose()


def test_upgrade_preserves_diagnostics(tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    config = Config()
    config.set_main_option("script_location", "src/water_meter_tracker/migrations")
    with engine.begin() as db:
        config.attributes["connection"] = db
        command.upgrade(config, "0005_diagnostics")
        db.exec_driver_sql("INSERT INTO diagnostics VALUES ('A','main','test','{}')")
    engine.dispose()
    engine = open_database(path)
    with engine.connect() as db:
        assert db.exec_driver_sql("SELECT result FROM diagnostics").scalar_one() == "{}"
        assert db.exec_driver_sql("SELECT count(*) FROM tariffs").scalar_one() == 0
        assert not db.exec_driver_sql("PRAGMA foreign_key_check").all()
    engine.dispose()
