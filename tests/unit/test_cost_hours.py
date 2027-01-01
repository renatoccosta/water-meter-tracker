from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from water_meter_tracker.allocation import Allocation, Share
from water_meter_tracker.billing import CostSource
from water_meter_tracker.cost_hours import CostHour, hourly_costs


def test_fold_and_same_hour_fee() -> None:
    first = datetime(2025, 11, 2, 1, 15, tzinfo=ZoneInfo("America/New_York"))
    second = first.replace(fold=1)
    shares = (
        Share(second, 0, "volume"),
        Share(first.replace(minute=55), 25, "fixed"),
        Share(first, 50, "tariff"),
    )
    assert hourly_costs([Allocation(CostSource.INVOICE, shares)]) == (
        CostHour(datetime(2025, 11, 2, 5, tzinfo=UTC), 75, 75),
        CostHour(datetime(2025, 11, 2, 6, tzinfo=UTC), 0, 75),
    )
    assert hourly_costs([]) == ()
