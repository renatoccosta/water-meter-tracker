from datetime import date
from decimal import Decimal as D

import pytest

from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier


def test_invalid_billing_values() -> None:
    day = date(2024, 1, 1)
    for bad in ("NaN", "Infinity", "-1"):
        with pytest.raises(ValueError):
            Tier(None, D(bad))
    for limit in (None, D(4), D(5)):
        with pytest.raises(ValueError):
            Tariff("test", day, 0, (Tier(limit, D(1)), Tier(D(4), D(2))))
    with pytest.raises(ValueError):
        Cycle(day, day)
    with pytest.raises(ValueError):
        Charge(CostSource.INVOICE, "a", 1, -1)
    with pytest.raises(ValueError):
        Charge(CostSource.ESTIMATE, "a", 1, 0)
