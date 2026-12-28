"""Independently compare an original hourly CSV with an offline SQLite archive."""

import argparse
import csv
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("database", type=Path)
    parser.add_argument("--timezone", default="America/Sao_Paulo")
    args = parser.parse_args()
    zone = ZoneInfo(args.timezone)
    source: dict[tuple[str, datetime], Decimal] = {}
    stored: dict[tuple[str, datetime], Decimal] = {}
    with args.csv.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            local = datetime.strptime(row["start"], "%d.%m.%Y %H:%M")
            key = (row["statistic_id"], local)
            if key in source or row["unit"] != "m³":
                raise SystemExit("Duplicate or invalid unit")
            source[key] = Decimal(row["delta"].replace(",", "."))
    if not source:
        raise SystemExit("Missing observations")
    uri = args.database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise SystemExit("Invalid archive")
        for series, start, ml in db.execute(
            "SELECT series, start_utc, delta_ml FROM historical_consumption WHERE series=?",
            (next(iter(source))[0],),
        ):
            local = datetime.fromisoformat(start).astimezone(zone).replace(tzinfo=None)
            stored[series, local] = Decimal(ml) / 1_000_000
    if source != stored:
        raise SystemExit("Hourly mismatch")

    def aggregate(values: dict[tuple[str, datetime], Decimal]) -> dict[str, Decimal]:
        result: dict[str, Decimal] = {}
        for (_, at), value in values.items():
            for period in (at.strftime("%Y-%m"), at.strftime("%Y"), "total"):
                result[period] = result.get(period, Decimal(0)) + value
        return result

    original, archive = aggregate(source), aggregate(stored)
    if original != archive:
        raise SystemExit("Aggregate mismatch")
    counts = Counter(at.strftime("%Y-%m") for _, at in source)
    print(
        json.dumps(
            {
                "verified_hours": len(source),
                "hours_per_month": counts,
                "periods": {
                    k: {"csv_m3": str(v), "sqlite_m3": str(archive[k]), "difference_m3": "0"}
                    for k, v in sorted(original.items())
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
