from datetime import date

from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff
from water_meter_tracker.pricing import Estimate
from water_meter_tracker.reconciliation import Reconciliation


def test_priority_and_conflicts() -> None:
    estimate = Estimate(
        Cycle(date.min, date.max), Tariff("fixed", date.min, 100, ()), (), 0, 100, True
    )
    a, b = (Charge(CostSource.INVOICE, k, 1, 120, 1) for k in ("a", "b"))
    x, y = (Charge(CostSource.PROVIDER, k, 1, 90, 1) for k in ("x", "y"))
    assert Reconciliation(1, estimate, None, (), ()).amount_cents == 100
    assert Reconciliation(1, estimate, None, (), (x,)).selected_minus_estimate == -10
    result = Reconciliation(1, estimate, None, (a,), (x, y))
    assert result.ambiguous and result.amount_cents == 120
    assert result.selected_minus_estimate == 20 and result.invoice_minus_provider is None
    assert Reconciliation(1, estimate, None, (a, b), (x,)).amount_cents is None
    assert Reconciliation(1, estimate, None, (), (x, y)).amount_cents is None
