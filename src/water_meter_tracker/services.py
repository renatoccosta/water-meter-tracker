"""Transactional management of installations and immutable observations."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from .domain import Conflict, Hour, Meter, Point, Reading, Source, hourly, reconcile, utc
from .persistence import Installation, Revision

PENDING_SERIAL = "serial-pending"


@dataclass(frozen=True)
class Record:
    id: int
    prior: int | None
    received: datetime
    reading: Reading
    deleted: bool


def _record(row: Revision) -> Record:
    return Record(
        row.id, row.prior, datetime.fromisoformat(row.received), row.reading(), row.deleted
    )


def _meter(db: Session, meter_id: int) -> Installation:
    meter = db.get(Installation, meter_id)
    if meter is None:
        raise LookupError("unknown_meter")
    return meter


def _active(db: Session, meter_id: int) -> list[Revision]:
    replaced = select(Revision.prior).where(Revision.prior.is_not(None))
    return list(
        db.scalars(
            select(Revision).where(
                Revision.meter_id == meter_id,
                Revision.id.not_in(replaced),
                Revision.deleted.is_(False),
            )
        )
    )


def _check_boundary(db: Session, meter: Installation, readings: list[Reading]) -> None:
    cutoff = db.scalar(
        text(
            "SELECT measured FROM handoffs JOIN revisions ON anchor=id WHERE unit=:u AND channel=:c"
        ),
        {"u": meter.unit, "c": meter.channel},
    )
    if cutoff and any(r.measured.isoformat() <= cutoff for r in readings):
        raise Conflict("overlapping_archive")


def _validate(db: Session, meter: Installation) -> None:
    rows = _active(db, meter.id)
    for row in rows:
        if row.measured < meter.installed or (meter.retired and row.measured >= meter.retired):
            raise Conflict("outside_installation")
    reconcile(row.reading() for row in rows)


def _install(db: Session, unit: str, channel: str, serial: str, start: str) -> Meter:
    if any(not s or s != s.strip() for s in (unit, channel, serial)):
        raise ValueError("invalid_meter")
    existing = db.scalar(
        select(Installation).filter_by(unit=unit, channel=channel, installed=start)
    )
    if existing and (existing.serial == serial or serial == PENDING_SERIAL):
        return existing.snapshot()
    for other in db.scalars(select(Installation)):
        if other.retired and other.retired <= start:
            continue
        if (serial != PENDING_SERIAL and other.serial == serial) or (other.unit, other.channel) == (
            unit,
            channel,
        ):
            raise Conflict("overlapping_installation")
    row = Installation(unit=unit, channel=channel, serial=serial, installed=start)
    db.add(row)
    db.flush()
    return row.snapshot()


def _retire(db: Session, meter: Installation, end: str) -> None:
    if end <= meter.installed or (meter.retired and meter.retired != end):
        raise Conflict("invalid_retirement")
    meter.retired = end
    _validate(db, meter)


def _append(
    db: Session, reading: Reading, prior: int | None = None, deleted: bool = False
) -> Record:
    meter = _meter(db, reading.meter_id)
    _check_boundary(db, meter, [reading])
    row = _revision(reading, prior, deleted)
    db.add(row)
    db.flush()
    _validate(db, meter)
    return _record(row)


def _revision(reading: Reading, prior: int | None, deleted: bool) -> Revision:
    return Revision(
        meter_id=reading.meter_id,
        prior=prior,
        received=datetime.now(UTC).isoformat(),
        measured=reading.measured.isoformat(),
        volume=str(reading.volume),
        source=reading.source.value,
        adapter=reading.adapter,
        external_id=reading.external_id,
        estimated=reading.estimated,
        reset=reading.reset,
        metadata_json=reading.metadata,
        deleted=deleted,
    )


def _latest(db: Session, row: Revision) -> Record:
    while child := db.scalar(select(Revision).where(Revision.prior == row.id)):
        row = child
    return _record(row)


def _same(left: Reading, right: Reading) -> bool:
    return left == right and left.resolution_ml == right.resolution_ml


class Tracker:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    @contextmanager
    def _transaction(self, *, write: bool = True) -> Generator[Session]:
        with Session(self.engine) as db, db.begin():
            connection = db.connection()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def install(self, unit: str, serial: str, at: datetime, channel: str = "main") -> Meter:
        with self._transaction() as db:
            return _install(db, unit, channel, serial, utc(at).isoformat())

    def bind_serial(self, meter_id: int, serial: str) -> Meter:
        """Resolve a provisional installation once, preserving its identity and revisions."""
        if not serial or serial != serial.strip() or serial == PENDING_SERIAL:
            raise Conflict("invalid_serial")
        with self._transaction() as db:
            meter = _meter(db, meter_id)
            if meter.retired is not None or meter.installed > datetime.now(UTC).isoformat():
                raise Conflict("inactive_meter")
            if meter.serial == serial:
                return meter.snapshot()
            if meter.serial != PENDING_SERIAL:
                raise Conflict("serial_change_requires_review")
            overlap = select(Installation.id).where(
                Installation.serial == serial,
                Installation.retired.is_(None) | (Installation.retired > meter.installed),
            )
            if db.scalar(overlap) is not None:
                raise Conflict("serial_already_assigned")
            meter.serial = serial
            return meter.snapshot()

    def meters(self, unit: str) -> list[Meter]:
        with self._transaction(write=False) as db:
            query = select(Installation).where(Installation.unit == unit).order_by(Installation.id)
            return [row.snapshot() for row in db.scalars(query)]

    def retire(self, meter_id: int, at: datetime) -> None:
        with self._transaction() as db:
            _retire(db, _meter(db, meter_id), utc(at).isoformat())

    def replace(self, meter_id: int, serial: str, at: datetime) -> Meter:
        with self._transaction() as db:
            meter = _meter(db, meter_id)
            end = utc(at).isoformat()
            _retire(db, meter, end)
            return _install(db, meter.unit, meter.channel, serial, end)

    def history(self, meter_id: int) -> list[Record]:
        with self._transaction(write=False) as db:
            _meter(db, meter_id)
            query = select(Revision).where(Revision.meter_id == meter_id).order_by(Revision.id)
            return [_record(row) for row in db.scalars(query)]

    def points(self, unit: str, channel: str = "main") -> list[Point]:
        with self._transaction(write=False) as db:
            ids = db.scalars(
                select(Installation.id).where(
                    Installation.unit == unit, Installation.channel == channel
                )
            )
            return reconcile(row.reading() for mid in ids for row in _active(db, mid))

    def bind_archive(self, series: str, anchor: Reading) -> Record:
        """Attach a confirmed register to the last hour of a complete archive."""
        if anchor.source != Source.HISTORICAL or anchor.reset:
            raise ValueError("historical_anchor_required")
        with self._transaction() as db:
            meter = _meter(db, anchor.meter_id)
            end = db.scalar(
                text("SELECT MAX(start_utc) FROM historical_consumption WHERE series=:s"),
                {"s": series},
            )
            if anchor.measured.replace(minute=0, second=0, microsecond=0).isoformat() != end:
                raise Conflict("anchor_hour_mismatch")
            existing = db.scalar(
                text("SELECT anchor FROM handoffs WHERE series=:s OR (unit=:u AND channel=:c)"),
                {"s": series, "u": meter.unit, "c": meter.channel},
            )
            if existing is not None:
                row = db.get(Revision, existing)
                if (
                    row
                    and _same(row.reading(), anchor)
                    and db.scalar(
                        text("SELECT series FROM handoffs WHERE anchor=:a"), {"a": existing}
                    )
                    == series
                ):
                    return _record(row)
                raise Conflict("handoff_already_bound")
            if (
                db.scalar(
                    select(Revision.id)
                    .join(Installation)
                    .where(Installation.unit == meter.unit, Installation.channel == meter.channel)
                )
                is not None
            ):
                raise Conflict("fresh_stream_required")
            record = _append(db, anchor)
            db.execute(
                text("INSERT INTO handoffs VALUES (:s,:u,:c,:a)"),
                {"s": series, "u": meter.unit, "c": meter.channel, "a": record.id},
            )
            return record

    def statistics(self, unit: str, channel: str = "main") -> list[Hour]:
        """Keep unknown historical states absent and add only post-anchor deltas."""
        with self._transaction(write=False) as db:
            ids = db.scalars(
                select(Installation.id).where(
                    Installation.unit == unit, Installation.channel == channel
                )
            )
            points = reconcile(row.reading() for mid in ids for row in _active(db, mid))
            physical = hourly(points)
            binding = db.execute(
                text("SELECT series,anchor FROM handoffs WHERE unit=:u AND channel=:c"),
                {"u": unit, "c": channel},
            ).first()
            if binding is None:
                return physical
            anchor = db.get(Revision, binding[1])
            if not anchor or not points or not _same(points[0].reading, anchor.reading()):
                raise Conflict("invalid_handoff")
            total = 0
            result: list[Hour] = []
            for start, delta in db.execute(
                text(
                    "SELECT start_utc,delta_ml FROM historical_consumption "
                    "WHERE series=:s ORDER BY start_utc"
                ),
                {"s": binding[0]},
            ):
                total += delta
                result.append(Hour(datetime.fromisoformat(start), None, total))
            if not result or result[-1].start != physical[0].start:
                raise Conflict("archive_boundary_changed")
            result.pop()
            result.extend(Hour(h.start, h.state_ml, total + h.total_ml) for h in physical)
            return result

    def observations(self, meter_id: int) -> list[Record]:
        with self._transaction(write=False) as db:
            _meter(db, meter_id)
            rows = sorted(_active(db, meter_id), key=lambda row: (row.measured, row.id))
            return [_record(row) for row in rows]

    def revision(self, revision_id: int) -> Record:
        with self._transaction(write=False) as db:
            row = db.get(Revision, revision_id)
            if row is None:
                raise LookupError("unknown_revision")
            return _record(row)

    def submit(self, reading: Reading) -> Record:
        return self.submit_with_status(reading)[0]

    def submit_with_status(self, reading: Reading) -> tuple[Record, bool]:
        with self._transaction() as db:
            query = select(Revision).where(
                Revision.meter_id == reading.meter_id,
                Revision.source == reading.source,
                Revision.adapter == reading.adapter,
                Revision.external_id == reading.external_id,
            )
            matches = query.where(Revision.measured == reading.measured.isoformat())
            for row in db.scalars(matches.order_by(Revision.id.desc())):
                if _same(row.reading(), reading):
                    return _latest(db, row), False
            if reading.external_id and db.scalar(query):
                raise Conflict("external_id_reused")
            return _append(db, reading), True

    def import_history(
        self,
        readings: list[Reading],
        validate: Callable[[list[Point]], None],
        *,
        apply: bool = False,
    ) -> int:
        """Validate one complete stream before appending any observations."""
        if not readings or any(r.source != Source.HISTORICAL for r in readings):
            raise ValueError("historical_readings_required")
        with self._transaction(write=apply) as db:
            first = _meter(db, readings[0].meter_id)
            meters = {
                m.id: m
                for m in db.scalars(
                    select(Installation).filter_by(unit=first.unit, channel=first.channel)
                )
            }
            active = [row.reading() for mid in meters for row in _active(db, mid)]
            known: set[tuple[Reading, int]] = set()
            ids: set[tuple[int, str, str]] = set()
            for row in db.scalars(
                select(Revision).where(
                    Revision.meter_id.in_(list(meters)), Revision.source == Source.HISTORICAL.value
                )
            ):
                item = row.reading()
                known.add((item, item.resolution_ml))
                if item.external_id:
                    ids.add((item.meter_id, item.adapter, item.external_id))
            pending: list[Reading] = []
            for index, item in enumerate(readings, 1):
                if item.meter_id not in meters:
                    raise Conflict(f"record {index}: different_stream")
                meter = meters[item.meter_id]
                at = item.measured.isoformat()
                if at < meter.installed or (meter.retired and at >= meter.retired):
                    raise Conflict(f"record {index}: outside_installation")
                identity = (item, item.resolution_ml)
                if identity in known:
                    continue
                key = (item.meter_id, item.adapter, item.external_id)
                if item.external_id and key in ids:
                    raise Conflict(f"record {index}: external_id_reused")
                known.add(identity)
                ids.add(key)
                pending.append(item)
            _check_boundary(db, first, pending)
            validate(reconcile(active + pending))
            if apply:
                db.add_all(_revision(item, None, False) for item in pending)
            return len(pending)

    def correct(self, revision_id: int, reading: Reading) -> Record:
        return self._revise(revision_id, reading)

    def delete(self, revision_id: int) -> Record:
        return self._revise(revision_id, None)

    def _revise(self, revision_id: int, replacement: Reading | None) -> Record:
        with self._transaction() as db:
            row = db.get(Revision, revision_id)
            if row is None:
                raise LookupError("unknown_revision")
            if db.scalar(text("SELECT 1 FROM handoffs WHERE anchor=:a"), {"a": revision_id}):
                raise Conflict("protected_anchor")
            original = row.reading()
            child = db.scalar(select(Revision).where(Revision.prior == revision_id))
            if child:
                if (child.deleted and replacement is None) or (
                    not child.deleted and replacement and _same(child.reading(), replacement)
                ):
                    return _latest(db, child)
                raise Conflict("stale_revision")
            if replacement is None:
                return _record(row) if row.deleted else _append(db, original, revision_id, True)
            if (original.meter_id, original.source, original.adapter, original.external_id) != (
                replacement.meter_id,
                replacement.source,
                replacement.adapter,
                replacement.external_id,
            ):
                raise Conflict("identity_changed")
            if not row.deleted and _same(original, replacement):
                return _record(row)
            for other in _active(db, row.meter_id):
                if other.id != revision_id and _same(other.reading(), replacement):
                    raise Conflict("duplicate_correction")
            return _append(db, replacement, revision_id)
