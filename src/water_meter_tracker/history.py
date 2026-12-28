"""Offline historical import. No workers or Home Assistant credentials."""

import argparse
import csv
import json
import re
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import URL, create_engine
from sqlalchemy.exc import SQLAlchemyError

from .domain import Point, Reading, Source
from .services import Tracker

MONTH = r"[1-9][0-9]{3}-(?:0[1-9]|1[0-2])"


def rows(
    path: Path, required: set[str], optional: set[str]
) -> Iterator[tuple[int, dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = stream.readline()
        delimiter = ";" if ";" in header else ","
        fields = header.strip().split(delimiter)
        if (
            not required.issubset(fields)
            or set(fields) - required - optional
            or len(fields) != len(set(fields))
        ):
            raise ValueError("invalid_header")
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        for values in reader:
            if not values:
                continue
            if len(values) != len(fields):
                raise ValueError(f"line {reader.line_num + 1}: column_count")
            yield reader.line_num + 1, dict(zip(fields, values, strict=True))


def volume(raw: str) -> Decimal:
    if not re.fullmatch(r"[0-9]{1,12}([.,][0-9]{1,6})?", raw):
        raise ValueError("invalid_volume")
    return Decimal(raw.replace(",", "."))


def load(path: Path) -> list[Reading]:
    readings: list[Reading] = []
    now = datetime.now(UTC)
    for line, row in rows(
        path, {"meter_id", "measured", "volume"}, {"external_id", "adapter", "reset", "estimated"}
    ):
        try:
            if (
                not re.fullmatch(r"[1-9][0-9]{0,18}", row["meter_id"])
                or int(row["meter_id"]) >= 2**63
            ):
                raise ValueError
            if any(row.get(flag, "") not in {"", "0", "1"} for flag in ("reset", "estimated")):
                raise ValueError
            at = datetime.fromisoformat(row["measured"])
            if at.utcoffset() is None or at > now:
                raise ValueError
            readings.append(
                Reading(
                    int(row["meter_id"]),
                    at,
                    volume(row["volume"]),
                    Source.HISTORICAL,
                    row.get("adapter", ""),
                    row.get("external_id", ""),
                    estimated=row.get("estimated") == "1",
                    reset=row.get("reset") == "1",
                )
            )
        except (ValueError, OverflowError):
            raise ValueError(f"line {line}: invalid_reading") from None
    if not readings:
        raise ValueError("empty_file")
    return readings


def reference(path: Path) -> dict[str, int]:
    expected: dict[str, int] = {}
    for line, row in rows(path, {"period", "consumption"}, set()):
        period = row["period"]
        if period in expected or not re.fullmatch(f"({MONTH}|[0-9]{{4}})", period):
            raise ValueError(f"line {line}: invalid_period")
        expected[period] = int(volume(row["consumption"]) * 1_000_000)
    return expected


def totals(points: list[Point], zone: ZoneInfo, start: str, end: str) -> dict[str, int]:
    if not re.fullmatch(MONTH, start) or not re.fullmatch(MONTH, end) or start > end:
        raise ValueError("invalid_period_range")
    result: dict[str, int] = {}
    year, month = map(int, start.split("-"))
    while (key := f"{year:04d}-{month:02d}") <= end:
        result[key] = 0
        result[key[:4]] = 0
        year += month // 12
        month = month % 12 + 1
    for point in points:
        key = point.reading.measured.astimezone(zone).isoformat()[:7]
        if key in result:
            result[key] += point.delta_ml
            result[key[:4]] += point.delta_ml
    return result


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--timezone", default="America/Sao_Paulo")
    parser.add_argument("--start", default="2024-01")
    parser.add_argument("--end", required=True)
    parser.add_argument("--expected", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply and not args.expected:
        parser.error("--apply requires --expected")
    try:
        zone = ZoneInfo(args.timezone)
        data = load(args.csv)
        expected = reference(args.expected) if args.expected else None
        if not args.database.is_file():
            raise ValueError("existing_database_required")
        months = [item.measured.astimezone(zone).isoformat()[:7] for item in data]
        if not any(args.start <= month <= args.end for month in months):
            raise ValueError("empty_reporting_window")
        if len({r.measured for r, m in zip(data, months, strict=True) if m < args.start}) > 1:
            raise ValueError("multiple_pre_window_baselines")
        for month in months:
            if month > args.end:
                raise ValueError("reading_after_end")

        def verify(points: list[Point]) -> None:
            actual = totals(points, zone, args.start, args.end)
            observed = {p.reading.measured.astimezone(zone).isoformat()[:7] for p in points}
            print(
                json.dumps(
                    {
                        "consumption_m3": {
                            k: format(Decimal(v).scaleb(-6), "f") for k, v in actual.items()
                        },
                        "months_without_readings": [
                            k for k in actual if len(k) == 7 and k not in observed
                        ],
                        "prior_baseline": any(k < args.start for k in observed),
                        "comparison": "unchecked"
                        if expected is None
                        else ("matched" if expected == actual else "mismatch"),
                        "differences": []
                        if expected is None
                        else sorted(
                            k
                            for k in actual.keys() | expected.keys()
                            if actual.get(k) != expected.get(k)
                        ),
                    }
                )
            )
            if expected is not None and expected != actual:
                raise ValueError("totals_mismatch")

        mode = "rw" if args.apply else "ro"
        engine = create_engine(
            URL.create(
                "sqlite",
                database=args.database.resolve().as_uri(),
                query={"mode": mode, "uri": "true"},
            )
        )
        try:
            count = Tracker(engine).import_history(data, verify, apply=args.apply)
        finally:
            engine.dispose()
        print(
            json.dumps(
                {
                    "mode": "applied" if args.apply else "preview",
                    "new": count,
                    "duplicates": len(data) - count,
                }
            )
        )
        return 0
    except (UnicodeError, csv.Error, OSError, SQLAlchemyError, ZoneInfoNotFoundError):
        print("Check CSV encoding, timezone and migrated database", file=sys.stderr)
    except (ValueError, LookupError) as error:
        print(str(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(run())
