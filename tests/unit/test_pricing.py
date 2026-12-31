from datetime import date
from decimal import Decimal as D

import pytest

from water_meter_tracker.billing import Tariff, Tier
from water_meter_tracker.pricing import cost_cents


def test_marginal_limits_and_fixed_fee() -> None:
    plan = Tariff("test", date.min, 123, (Tier(D(15), D(10)), Tier(D(20), D(22))))
    assert [cost_cents(plan, n * 1_000_000) for n in (0, 15, 16, 20)] == [123, 15123, 17323, 26123]
    with pytest.raises(ValueError, match="outside"):
        cost_cents(plan, 20_000_001)
    with pytest.raises(ValueError, match="invalid"):
        cost_cents(plan, -1)
    assert cost_cents(Tariff("fixed", date.min, 123, ()), 999999) == 123


def test_rounding_at_half_cent() -> None:
    plan = Tariff("test", date.min, 0, (Tier(None, D("0.01")),))
    assert [cost_cents(plan, n) for n in (499999, 500000, 500001)] == [0, 1, 1]
