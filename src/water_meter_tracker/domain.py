"""Exact physical readings and deterministic consumption projections."""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from itertools import groupby


class Source(StrEnum):
    MANUAL = "MANUAL"
    HISTORICAL = "HISTORICAL"
    PROVIDER = "PROVIDER"
    DEVICE = "DEVICE"


class Conflict(ValueError):
    """The proposed change would make the history ambiguous."""


def utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise ValueError("timezone_required")
    return value.astimezone(UTC)


@dataclass(frozen=True)
class Reading:
    meter_id: int
    measured: datetime
    volume: Decimal
    source: Source
    adapter: str = ""
    external_id: str = ""
    estimated: bool = False
    reset: bool = False
    metadata: str = "{}"

    def __post_init__(self) -> None:
        object.__setattr__(self, "measured", utc(self.measured))
        if type(self.source) is not Source or self.meter_id <= 0:
            raise ValueError("invalid_identity")
        if type(self.volume) is not Decimal or not self.volume.is_finite():
            raise ValueError("finite_decimal_required")
        if not 0 <= self.volume < 10**12 or self.volume.as_tuple().exponent not in range(-6, 1):
            raise ValueError("invalid_volume_or_precision")
        if type(self.estimated) is not bool or type(self.reset) is not bool:
            raise ValueError("invalid_flag")
        if self.adapter != self.adapter.strip() or self.external_id != self.external_id.strip():
            raise ValueError("invalid_identifier")
        if not isinstance(json.loads(self.metadata), dict):
            raise ValueError("metadata_object_required")

    @property
    def ml(self) -> int:
        whole, _, fraction = format(self.volume, "f").partition(".")
        return int(whole) * 1_000_000 + int(fraction.ljust(6, "0"))

    @property
    def resolution_ml(self) -> int:
        return 10 ** (6 - len(format(self.volume, "f").partition(".")[2]))


@dataclass(frozen=True)
class Meter:
    id: int
    unit: str
    serial: str
    installed: datetime
    retired: datetime | None
    channel: str


@dataclass(frozen=True)
class Point:
    reading: Reading
    previous: datetime | None
    delta_ml: int
    total_ml: int


@dataclass(frozen=True)
class Hour:
    start: datetime
    state_ml: int | None
    total_ml: int


def reconcile(readings: Iterable[Reading]) -> list[Point]:
    """One installation chain, ordered by effective time. No interpolation."""

    def order(r: Reading) -> tuple[datetime, int, bool, str, str, str, str]:
        return (
            r.measured,
            r.resolution_ml,
            r.estimated,
            r.source,
            r.adapter,
            r.external_id,
            r.metadata,
        )

    points: list[Point] = []
    previous: Reading | None = None
    total = 0
    for _, group in groupby(sorted(readings, key=order), key=lambda r: r.measured):
        best, *others = group
        for other in others:
            # Round the most precise observation to the other source's resolution.
            step = other.resolution_ml
            rounded = ((best.ml + step // 2) // step) * step
            if other.ml != rounded or best.reset != other.reset or best.meter_id != other.meter_id:
                raise Conflict("conflicting_observations")
        if best.reset or previous is None or previous.meter_id != best.meter_id:
            previous = None
        delta = best.ml - previous.ml if previous else 0
        if delta < 0:
            raise Conflict("decreasing_reading")
        total += delta
        points.append(Point(best, previous.measured if previous else None, delta, total))
        previous = best
    return points


def hourly(points: Iterable[Point]) -> list[Hour]:
    hours: dict[datetime, Hour] = {}
    for point in points:
        start = point.reading.measured.replace(minute=0, second=0, microsecond=0)
        hours[start] = Hour(start, point.reading.ml, point.total_ml)
    return list(hours.values())
