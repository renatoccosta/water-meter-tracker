"""SQLite storage. Timestamp strings always use UTC ISO format."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, ForeignKey, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .domain import Meter, Reading, Source


class Base(DeclarativeBase):
    pass


class Installation(Base):
    __tablename__ = "meters"

    id: Mapped[int] = mapped_column(primary_key=True)
    unit: Mapped[str]
    channel: Mapped[str]
    serial: Mapped[str]
    installed: Mapped[str]
    retired: Mapped[str | None]

    def snapshot(self) -> Meter:
        return Meter(
            self.id,
            self.unit,
            self.serial,
            datetime.fromisoformat(self.installed),
            datetime.fromisoformat(self.retired) if self.retired else None,
            self.channel,
        )


class Revision(Base):
    __tablename__ = "revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    meter_id: Mapped[int] = mapped_column(ForeignKey("meters.id"))
    prior: Mapped[int | None] = mapped_column(ForeignKey("revisions.id"))
    received: Mapped[str]
    measured: Mapped[str]
    volume: Mapped[str]
    source: Mapped[str]
    adapter: Mapped[str]
    external_id: Mapped[str]
    estimated: Mapped[bool]
    reset: Mapped[bool]
    metadata_json: Mapped[str]
    deleted: Mapped[bool]

    def reading(self) -> Reading:
        return Reading(
            self.meter_id,
            datetime.fromisoformat(self.measured),
            Decimal(self.volume),
            Source(self.source),
            self.adapter,
            self.external_id,
            self.estimated,
            self.reset,
            self.metadata_json,
        )


def open_database(path: Path) -> Engine:
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)))
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
    except Exception:
        engine.dispose()
        raise
    return engine


def remember_hours(
    engine: Engine, target: str, unit: str, channel: str, starts: list[datetime]
) -> set[datetime]:
    """Reserve a destination for one chain before attempting any remote write."""
    with engine.begin() as db:
        db.exec_driver_sql("BEGIN IMMEDIATE")
        reserve_target(db, target, unit, channel, "water")
        known = {
            datetime.fromisoformat(row[0])
            for row in db.exec_driver_sql(
                "SELECT start FROM statistics_hours WHERE target = ?", (target,)
            )
        }
        new = set(starts) - known
        if new:
            db.exec_driver_sql(
                "INSERT INTO statistics_hours VALUES (?, ?)",
                [(target, start.isoformat()) for start in new],
            )
        return known


def reserve_target(db: Connection, target: str, unit: str, channel: str, kind: str) -> None:
    db.exec_driver_sql(
        "INSERT OR IGNORE INTO statistics_targets(target,unit,channel,kind) VALUES (?,?,?,?)",
        (target, unit, channel, kind),
    )
    owner = db.exec_driver_sql(
        "SELECT unit,channel,kind FROM statistics_targets WHERE target=?", (target,)
    ).one()
    if tuple(owner) != (unit, channel, kind):
        raise ValueError("statistic_already_bound")
