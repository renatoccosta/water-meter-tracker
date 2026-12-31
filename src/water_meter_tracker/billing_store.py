"""Serialized, replay-safe writes scoped to one consumption stream."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, Engine, RowMapping

from .billing import Charge, CostSource, Cycle, Tariff, Tier
from .pricing import Estimate, estimate_cycle
from .reconciliation import Reconciliation
from .services import Tracker


class BillingStore:
    def __init__(self, engine: Engine, unit: str, channel: str):
        if not unit.strip() or not channel.strip():
            raise ValueError("missing_stream")
        self.engine = engine
        self.stream = (unit, channel)

    @contextmanager
    def _write(self) -> Generator[Connection]:
        with self.engine.begin() as db:
            db.exec_driver_sql("PRAGMA foreign_keys=ON")
            db.exec_driver_sql("BEGIN IMMEDIATE")
            yield db

    def _tariff(self, db: Connection, day: date) -> Tariff | None:
        row = db.exec_driver_sql(
            """SELECT id,name,effective,fixed_cents FROM tariffs
            WHERE unit=? AND channel=? AND effective<=? ORDER BY effective DESC LIMIT 1""",
            (*self.stream, day.isoformat()),
        ).first()
        if row is None:
            return None
        tiers = db.exec_driver_sql(
            "SELECT upper_m3,rate_brl FROM tariff_tiers WHERE tariff_id=? ORDER BY position",
            (row.id,),
        )
        return Tariff(
            row.name,
            date.fromisoformat(row.effective),
            row.fixed_cents,
            tuple(
                Tier(Decimal(limit) if limit is not None else None, Decimal(rate))
                for limit, rate in tiers
            ),
        )

    def tariff_at(self, day: date) -> Tariff | None:
        with self.engine.connect() as db:
            return self._tariff(db, day)

    def tariffs(self) -> list[Tariff]:
        with self.engine.connect() as db:
            dates = (
                db.exec_driver_sql(
                    "SELECT effective FROM tariffs WHERE unit=? AND channel=? ORDER BY effective",
                    self.stream,
                )
                .scalars()
                .all()
            )
            return [t for day in dates if (t := self._tariff(db, date.fromisoformat(day)))]

    def invoices(self) -> list[Charge]:
        with self.engine.connect() as db:
            rows = db.exec_driver_sql(
                """SELECT * FROM charges WHERE unit=? AND channel=? AND source=?
                ORDER BY reference, revision""",
                (*self.stream, CostSource.INVOICE.value),
            )
            return [_charge(row) for row in rows.mappings()]

    def add_tariff(self, tariff: Tariff) -> None:
        with self._write() as db:
            old = self._tariff(db, tariff.effective)
            if old and old.effective == tariff.effective:
                if old != tariff:
                    raise ValueError("tariff_conflict")
                return
            key = db.exec_driver_sql(
                "INSERT INTO tariffs(unit,channel,effective,name,fixed_cents) VALUES(?,?,?,?,?)",
                (*self.stream, tariff.effective.isoformat(), tariff.name, tariff.fixed_cents),
            ).lastrowid
            for index, tier in enumerate(tariff.tiers):
                db.exec_driver_sql(
                    "INSERT INTO tariff_tiers VALUES(?,?,?,?)",
                    (
                        key,
                        index,
                        str(tier.upper_m3) if tier.upper_m3 is not None else None,
                        str(tier.rate_brl),
                    ),
                )

    def cycles(self) -> dict[int, Cycle]:
        with self.engine.connect() as db:
            rows = db.exec_driver_sql(
                "SELECT id,start,end FROM billing_cycles WHERE unit=? AND channel=? ORDER BY start",
                self.stream,
            )
            return {
                key: Cycle(date.fromisoformat(start), date.fromisoformat(end))
                for key, start, end in rows
            }

    def add_cycle(self, cycle: Cycle) -> int:
        start, end = cycle.start.isoformat(), cycle.end.isoformat()
        with self._write() as db:
            row = db.exec_driver_sql(
                """SELECT id,start,end FROM billing_cycles
                WHERE unit=? AND channel=? AND start<? AND end>?""",
                (*self.stream, end, start),
            ).first()
            if row:
                if (row.start, row.end) != (start, end):
                    raise ValueError("cycle_overlap")
                return int(row.id)
            return int(
                db.exec_driver_sql(
                    "INSERT INTO billing_cycles(unit,channel,start,end) VALUES(?,?,?,?) "
                    "RETURNING id",
                    (*self.stream, start, end),
                ).scalar_one()
            )

    def history(self, source: CostSource, reference: str) -> list[Charge]:
        with self.engine.connect() as db:
            rows = db.exec_driver_sql(
                """SELECT * FROM charges WHERE unit=? AND channel=? AND source=? AND reference=?
                ORDER BY revision""",
                (*self.stream, source.value, reference),
            )
            return [_charge(r) for r in rows.mappings()]

    def current_charges(self, cycle_id: int | None) -> tuple[Charge, ...]:
        """Filter after revision selection: a correction may move or unlink a document."""
        with self.engine.connect() as db:
            rows = db.exec_driver_sql(
                """WITH ranked AS (
                    SELECT *, row_number() OVER (
                        PARTITION BY source, reference ORDER BY revision DESC
                    ) AS rank FROM charges WHERE unit=? AND channel=?
                )
                SELECT * FROM ranked WHERE rank=1 AND cycle_id IS ?
                ORDER BY source, reference""",
                (*self.stream, cycle_id),
            )
            return tuple(_charge(r) for r in rows.mappings())

    def reconcile(self, cycle_id: int, zone: ZoneInfo) -> Reconciliation:
        estimate = None
        error = None
        try:
            estimate = self.estimate(cycle_id, zone)
        except ValueError as exc:
            if str(exc) not in {
                "missing_tariff",
                "mid_cycle_tariff_change",
                "missing_cycle_baseline",
                "volume_outside_tariff",
            }:
                raise
            error = str(exc)
        charges = self.current_charges(cycle_id)
        return Reconciliation(
            cycle_id,
            estimate,
            error,
            tuple(c for c in charges if c.source == CostSource.INVOICE),
            tuple(c for c in charges if c.source == CostSource.PROVIDER),
        )

    def record(self, charge: Charge) -> None:
        key = (*self.stream, charge.source.value, charge.reference)
        values = (
            charge.amount_cents,
            charge.cycle_id,
            charge.competence.isoformat() if charge.competence else None,
            charge.due.isoformat() if charge.due else None,
            int(charge.average),
        )
        with self._write() as db:
            old = db.exec_driver_sql(
                """SELECT amount_cents,cycle_id,competence,due,average FROM charges
                WHERE unit=? AND channel=? AND source=? AND reference=? AND revision=?""",
                (*key, charge.revision),
            ).first()
            if old:
                if tuple(old) != values:
                    raise ValueError("charge_conflict")
                return
            count = db.exec_driver_sql(
                """SELECT count(*) FROM charges
                WHERE unit=? AND channel=? AND source=? AND reference=?""",
                key,
            ).scalar_one()
            if charge.revision != count + 1:
                raise ValueError("revision_gap")
            db.exec_driver_sql(
                """INSERT INTO charges(unit,channel,source,reference,revision,amount_cents,
                cycle_id,competence,due,average,recorded) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (*key, charge.revision, *values, datetime.now(UTC).isoformat()),
            )

    def estimate(self, cycle_id: int, zone: ZoneInfo) -> Estimate:
        """Rebuild on demand, without writing or overwriting financial evidence."""
        cycle = self.cycles().get(cycle_id)
        if cycle is None:
            raise ValueError("unknown_cycle")
        return self.estimate_period(cycle, zone)

    def estimate_period(self, cycle: Cycle, zone: ZoneInfo) -> Estimate:
        tariff = self.tariff_at(cycle.start)
        if tariff is None:
            raise ValueError("missing_tariff")
        latest = self.tariff_at(cycle.end - timedelta(days=1))
        if latest and cycle.start < latest.effective < cycle.end:
            raise ValueError("mid_cycle_tariff_change")
        return estimate_cycle(cycle, tariff, Tracker(self.engine).points(*self.stream), zone)


def _charge(row: RowMapping) -> Charge:
    return Charge(
        CostSource(row["source"]),
        row["reference"],
        row["revision"],
        row["amount_cents"],
        row["cycle_id"],
        date.fromisoformat(row["competence"]) if row["competence"] else None,
        date.fromisoformat(row["due"]) if row["due"] else None,
        bool(row["average"]),
    )
