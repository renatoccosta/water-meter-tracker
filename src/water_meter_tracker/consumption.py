"""Offline archive of hourly usage exports. Never produce physical readings."""

import argparse
import csv
import json
import sys
from dataclasses import astuple, dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError

from .history import rows, volume
from .persistence import open_database


@dataclass(frozen=True)
class Usage:
    series: str
    start_utc: str
    original_start: str
    timezone: str
    unit: str
    original_delta: str
    delta_ml: int


def load_usage(path: Path, zone: ZoneInfo) -> list[Usage]:
    result: list[Usage] = []
    previous: datetime | None = None
    for line, row in rows(path, {"statistic_id", "unit", "start", "delta"}, set()):
        try:
            local = datetime.strptime(row["start"], "%d.%m.%Y %H:%M").replace(tzinfo=zone)
            if local.minute or local.utcoffset() != local.replace(fold=1).utcoffset():
                raise ValueError
            at = local.astimezone(UTC)
            if previous and at != previous + timedelta(hours=1):
                raise ValueError
            if at > datetime.now(UTC) or row["unit"] != "m³" or not row["statistic_id"].strip():
                raise ValueError
            if result and row["statistic_id"] != result[0].series:
                raise ValueError
            delta = int(volume(row["delta"]) * 1_000_000)
            result.append(
                Usage(
                    row["statistic_id"],
                    at.isoformat(),
                    row["start"],
                    zone.key,
                    row["unit"],
                    row["delta"],
                    delta,
                )
            )
            previous = at
        except (ValueError, OverflowError):
            raise ValueError(f"line {line}: invalid or discontinuous hourly consumption") from None
    if not result:
        raise ValueError("empty_file")
    return result


def _read(db: Connection, series: str) -> dict[str, Usage]:
    rows_db = db.exec_driver_sql(
        """
        SELECT series,start_utc,original_start,timezone,unit,original_delta,delta_ml
        FROM historical_consumption WHERE series=? ORDER BY start_utc
    """,
        (series,),
    )
    return {row[1]: Usage(*row) for row in rows_db}


def archive(engine: Engine, data: list[Usage]) -> int:
    series = data[0].series
    with engine.begin() as db:
        db.exec_driver_sql("BEGIN IMMEDIATE")
        existing = _read(db, series)
        received = datetime.now(UTC).isoformat()
        pending = [(*astuple(row), received) for row in data if row.start_utc not in existing]
        if pending:
            if db.exec_driver_sql("SELECT 1 FROM handoffs WHERE series=?", (series,)).first():
                raise ValueError("archive_already_bound")
            db.exec_driver_sql(
                "INSERT INTO historical_consumption VALUES (?,?,?,?,?,?,?,?)", pending
            )
        if list(_read(db, series).values()) != data:
            raise ValueError("archive_mismatch: supply the complete unchanged series")
        return len(pending)


def usage_totals(data: list[Usage]) -> dict[str, str]:
    totals: dict[str, int] = {}
    for item in data:
        month = (
            datetime.fromisoformat(item.start_utc)
            .astimezone(ZoneInfo(item.timezone))
            .isoformat()[:7]
        )
        for key in (month, month[:4], "total"):
            totals[key] = totals.get(key, 0) + item.delta_ml
    return {key: format(Decimal(value).scaleb(-6), "f") for key, value in sorted(totals.items())}


def run() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--timezone", default="America/Sao_Paulo")
    parser.add_argument("--apply-to", type=Path, help="Dedicated archive SQLite path")
    args = parser.parse_args()
    try:
        data = load_usage(args.csv, ZoneInfo(args.timezone))
        added = None
        if args.apply_to:
            engine = open_database(args.apply_to)
            try:
                added = archive(engine, data)
            finally:
                engine.dispose()
        print(json.dumps({"hours": len(data), "new": added, "consumption_m3": usage_totals(data)}))
        return 0
    except (UnicodeError, OSError, SQLAlchemyError, csv.Error, ZoneInfoNotFoundError):
        print("Check input, timezone and database", file=sys.stderr)
    except ValueError as error:
        print(str(error), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(run())
