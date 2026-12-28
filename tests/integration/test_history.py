import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.history import load, run
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker


def test_import(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "meter data.sqlite3"
    engine = open_database(db)
    tracker = Tracker(engine)
    meter = tracker.install("sample", "one", datetime(2023, 1, 1, tzinfo=UTC))
    tracker.submit(
        Reading(meter.id, datetime(2024, 1, 15, tzinfo=UTC), Decimal("74.500"), Source.MANUAL)
    )
    data = tmp_path / "input.csv"
    data.write_text("""meter_id;measured;volume;external_id;estimated
1;2024-02-01T03:00:00Z;76,800;third;0
1;2023-12-31T23:00:00-03:00;74,224;first;0
1;2024-02-01T02:59:59Z;75,000;second;1
1;2024-02-01T03:00:00Z;76,800;third;0
""")
    reference = tmp_path / "totals.csv"
    args = [
        "history",
        str(data),
        "--database",
        str(db),
        "--end",
        "2024-02",
        "--expected",
        str(reference),
    ]
    reference.write_text("period,consumption\n2024-01,0.776\n2024-02,1.800\n2024,2.576\n")
    monkeypatch.setattr(sys, "argv", args)
    original = db.read_bytes()
    assert run() == 0 and db.read_bytes() == original
    assert '"new": 3' in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", [*args, "--apply"])
    valid = reference.read_text()
    for invalid in [
        valid.replace("2.576", "2.575"),
        valid.replace("0.776", "0.777"),
        valid.split("2024,")[0],
    ]:
        reference.write_text(invalid)
        assert run() == 1
        assert len(tracker.history(meter.id)) == 1
    reference.write_text(valid)
    assert run() == 0
    capsys.readouterr()
    assert run() == 0
    assert '"new": 0' in capsys.readouterr().out
    assert tracker.points("sample")[-1].total_ml == 2576000
    assert tracker.observations(meter.id)[2].reading.estimated
    assert tracker.observations(meter.id)[2].reading.source == Source.HISTORICAL
    assert len(tracker.history(meter.id)) == 4
    engine.dispose()


@pytest.mark.parametrize(
    "row",
    [
        "1,2024-01-01T12:00:00,74",
        "1,2024-01-01T12:00:00Z,0.0000001",
        "1,2024-01-01T12:00:00Z,-1",
        "1,2999-01-01T12:00:00Z,74",
        "1,2024-01-01T12:00:00Z,74,extra",
        "",
    ],
)
def test_bad_input(tmp_path: Path, row: str) -> None:
    path = tmp_path / "input.csv"
    path.write_text("meter_id,measured,volume\n" + row)
    with pytest.raises(ValueError):
        load(path)


def test_batch_is_atomic(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "test.sqlite3")
    tracker = Tracker(engine)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    tracker.install("A", "first", start)
    tracker.install("B", "second", start)
    first = Reading(1, start, Decimal("10"), Source.HISTORICAL, external_id="sample")
    for bad in [
        Reading(1, start.replace(day=2), Decimal("11"), Source.HISTORICAL, external_id="sample"),
        Reading(1, start.replace(day=2), Decimal("9"), Source.HISTORICAL),
        Reading(2, start, Decimal("11"), Source.HISTORICAL),
    ]:
        with pytest.raises(ValueError):
            tracker.import_history([first, bad], lambda _: None, apply=True)
        assert not tracker.history(1)
    engine.dispose()


def test_usage_archive(tmp_path: Path) -> None:
    from zoneinfo import ZoneInfo

    from water_meter_tracker.consumption import archive, load_usage, usage_totals

    path = tmp_path / "usage.csv"
    header = "statistic_id,unit,start,delta\n"
    first = "sample,m³,31.12.2023 23:00,0\n"
    second = "sample,m³,01.01.2024 00:00,1.224\n"
    path.write_text(header + first + second)
    zone = ZoneInfo("America/Sao_Paulo")
    data = load_usage(path, zone)
    assert data[0].start_utc == "2024-01-01T02:00:00+00:00"
    assert usage_totals(data)["2024"] == "1.224000"
    engine = open_database(tmp_path / "usage.sqlite3")
    assert archive(engine, data) == 2
    assert archive(engine, data) == 0
    assert Tracker(engine).meters("sample") == []
    path.write_text(
        header + first + second.replace("1.224", "2.224") + second.replace("00:00", "01:00")
    )
    with pytest.raises(ValueError, match="archive_mismatch"):
        archive(engine, load_usage(path, zone))
    assert archive(engine, data) == 0
    engine.dispose()
    for bad in [
        first,
        second.replace("00:00", "02:00"),
        second.replace("m³", "L"),
        second.replace("1.224", "-1"),
        second.replace("sample", "other"),
    ]:
        path.write_text(header + first + bad)
        with pytest.raises(ValueError):
            load_usage(path, zone)


def test_handoff(tmp_path: Path) -> None:
    from datetime import timedelta

    from water_meter_tracker.consumption import Usage, archive
    from water_meter_tracker.domain import Conflict

    engine = open_database(tmp_path / "bridge.sqlite3")
    tracker = Tracker(engine)
    start = datetime(2024, 1, 1, tzinfo=UTC)
    data = [
        Usage(
            "old",
            (start + timedelta(hours=i)).isoformat(),
            f"01.01.2024 0{i}:00",
            "UTC",
            "m³",
            str(i),
            i * 1_000_000,
        )
        for i in range(4)
    ]
    archive(engine, data[:3])
    at = start + timedelta(hours=2)
    meter = tracker.install("unit", "fixture", at)
    anchor = Reading(meter.id, at, Decimal("10.000"), Source.HISTORICAL, estimated=True)
    record = tracker.bind_archive("old", anchor)
    assert tracker.bind_archive("old", anchor) == record
    with pytest.raises(Conflict):
        tracker.delete(record.id)
    with pytest.raises(Conflict):
        tracker.submit(Reading(meter.id, at, Decimal("10.000"), Source.MANUAL))
    with pytest.raises(ValueError):
        archive(engine, data)
    later = tracker.submit(
        Reading(meter.id, at + timedelta(hours=1), Decimal("11.500"), Source.MANUAL)
    )
    assert [(h.state_ml, h.total_ml) for h in tracker.statistics("unit")] == [
        (None, 0),
        (None, 1000000),
        (10000000, 3000000),
        (11500000, 4500000),
    ]
    assert tracker.points("unit")[-1].total_ml == 1500000
    tracker.delete(later.id)
    assert tracker.statistics("unit")[-1].total_ml == 3000000
    engine.dispose()
