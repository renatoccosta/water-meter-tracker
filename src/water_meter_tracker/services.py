"""Transactional management of installations and immutable observations."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from .domain import Conflict, Meter, Point, Reading, reconcile, utc
from .persistence import Installation, Revision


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
        select(Installation).filter_by(unit=unit, channel=channel, serial=serial, installed=start)
    )
    if existing:
        return existing.snapshot()
    for other in db.scalars(select(Installation)):
        if other.retired and other.retired <= start:
            continue
        if other.serial == serial or (other.unit, other.channel) == (unit, channel):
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
    row = Revision(
        meter_id=meter.id,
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
    db.add(row)
    db.flush()
    _validate(db, meter)
    return _record(row)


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

    def correct(self, revision_id: int, reading: Reading) -> Record:
        return self._revise(revision_id, reading)

    def delete(self, revision_id: int) -> Record:
        return self._revise(revision_id, None)

    def _revise(self, revision_id: int, replacement: Reading | None) -> Record:
        with self._transaction() as db:
            row = db.get(Revision, revision_id)
            if row is None:
                raise LookupError("unknown_revision")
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
