"""Durable desired BRL hours. No transport or automatic publication."""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import Engine

from .billing import Cycle
from .billing_store import BillingStore
from .cost_hours import CostHour, rebuild_cost_hours
from .persistence import reserve_target


@dataclass(frozen=True)
class PendingCost:
    target: str
    hour: CostHour
    revision: int


def prepare_costs(
    store: BillingStore,
    target: str,
    zone: ZoneInfo,
    *,
    open_cycle: Cycle | None = None,
    endpoint: str = "",
    through: date | None = None,
) -> tuple[PendingCost, ...]:
    """Serialize the rebuild with evidence changes; only return committed work."""
    if not re.fullmatch(r"water_meter_tracker:[a-z0-9_]+", target):
        raise ValueError("invalid_cost_target")
    if endpoint:
        target = endpoint + "|" + target
    with store.engine.begin() as db:
        db.exec_driver_sql("PRAGMA foreign_keys=ON")
        db.exec_driver_sql("BEGIN IMMEDIATE")
        reserve_target(db, target, *store.stream, "cost")
        hours = rebuild_cost_hours(store, zone, open_cycle=open_cycle, through=through)
        # Even an unacknowledged hour might already exist remotely. Retain
        # removed hours with zero change and the corrected running sum.
        deltas = {
            row[0]: 0
            for row in db.exec_driver_sql("SELECT start FROM cost_hours WHERE target=?", (target,))
        }
        deltas.update((h.start.isoformat(), h.delta_cents) for h in hours)
        if endpoint and hours:
            # HA computes the first change relative to a preceding sample.
            deltas.setdefault((hours[0].start - timedelta(hours=1)).isoformat(), 0)
        total = 0
        rows: list[tuple[str, str, int, int]] = []
        for start, delta in sorted(deltas.items()):
            total += delta
            rows.append((target, start, delta, total))
        if rows:
            db.exec_driver_sql(
                """
                INSERT INTO cost_hours(target,start,delta_cents,total_cents) VALUES (?,?,?,?)
                ON CONFLICT(target,start) DO UPDATE SET
                    delta_cents=excluded.delta_cents,total_cents=excluded.total_cents,
                    revision=revision+1
                WHERE delta_cents != excluded.delta_cents OR total_cents != excluded.total_cents
            """,
                rows,
            )
        return tuple(
            PendingCost(target, CostHour(datetime.fromisoformat(start), delta, total), revision)
            for start, delta, total, revision in db.exec_driver_sql(
                """
                SELECT start,delta_cents,total_cents,revision FROM cost_hours
                WHERE target=? AND verified<revision ORDER BY start
            """,
                (target,),
            )
        )


def confirm_cost(engine: Engine, item: PendingCost) -> bool:
    """After remote verification only. Reject obsolete work, allow repeated confirmations."""
    hour = item.hour
    with engine.begin() as db:
        result = db.exec_driver_sql(
            """
            UPDATE cost_hours SET verified=revision
            WHERE target=? AND start=? AND revision=? AND delta_cents=? AND total_cents=?
        """,
            (
                item.target,
                hour.start.isoformat(),
                item.revision,
                hour.delta_cents,
                hour.total_cents,
            ),
        )
        return result.rowcount == 1
