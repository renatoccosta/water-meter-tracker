from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from water_meter_tracker.domain import Conflict, Reading, Source, hourly, reconcile

T = datetime.fromisoformat("2024-01-01T00:05:00-03:00")
BASE = Reading(1, T, Decimal("74.224"), Source.MANUAL)


@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity", "0.0000001", "1000000000000"])
def test_invalid_volume(value: str) -> None:
    with pytest.raises(ValueError):
        replace(BASE, volume=Decimal(value))


def test_timestamp_and_precision() -> None:
    with pytest.raises(ValueError, match="timezone"):
        replace(BASE, measured=T.replace(tzinfo=None))
    assert BASE.measured == datetime(2024, 1, 1, 3, 5, tzinfo=UTC)
    assert BASE.resolution_ml == 1000
    assert replace(BASE, volume=Decimal("0.000001")).ml == 1


def test_precision_independent_of_order() -> None:
    rounded = replace(BASE, volume=Decimal("74.22"), source=Source.PROVIDER)
    assert reconcile([rounded, BASE]) == reconcile([BASE, rounded]) == reconcile([BASE])
    with pytest.raises(Conflict):
        reconcile([BASE, replace(rounded, volume=Decimal("74.23"))])
    tie = replace(BASE, volume=Decimal("74.225"))
    assert reconcile([tie, replace(rounded, volume=Decimal("74.23"))])[0].reading == tie


def test_same_hour_and_gap() -> None:
    second = replace(BASE, measured=T + timedelta(minutes=1), volume=Decimal("74.225"))
    last = replace(BASE, measured=T + timedelta(hours=3), volume=Decimal("75.225"))
    hours = hourly(reconcile([last, BASE, second]))
    assert [(h.start.hour, h.state_ml, h.total_ml) for h in hours] == [
        (3, 74225000, 1000),
        (6, 75225000, 1001000),
    ]
    assert hourly([]) == []
