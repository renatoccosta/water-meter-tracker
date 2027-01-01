import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import SecretStr, ValidationError
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

from water_meter_tracker.config import Settings
from water_meter_tracker.domain import Hour, Reading, Source
from water_meter_tracker.integrations import workers
from water_meter_tracker.integrations.home_assistant import projection, synchronize
from water_meter_tracker.integrations.mqtt import messages
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker

T = datetime(2024, 1, 1, tzinfo=UTC)
H = timedelta(hours=1)


def test_config_and_discovery() -> None:
    settings = Settings()
    assert not settings.ha_enabled and not settings.mqtt_enabled
    with pytest.raises(ValidationError):
        Settings(ha_enabled=True, unit="sample")
    with pytest.raises(ValidationError):
        Settings(mqtt_enabled=True, unit="sample", mqtt_host="localhost", mqtt_prefix="bad/#")
    reading = Reading(1, T, Decimal("1.234567"), Source.PROVIDER, "sample")
    payloads = messages(settings, reading)
    configs = [json.loads(v) for k, v in payloads.items() if k.endswith("/config")]
    assert len(configs) == 3 and all("state_class" not in c for c in configs)
    assert all(c["availability_topic"] == "water_meter_tracker/dev/availability" for c in configs)
    assert json.loads(payloads[settings.mqtt_prefix + "state"]) == {
        "value": "1.234567",
        "source": "PROVIDER",
        "measured": T.isoformat(),
        "adapter": "sample",
    }
    assert json.loads(messages(settings, None)[settings.mqtt_prefix + "state"])["value"] is None
    prod = messages(Settings(mqtt_prefix="water_meter_tracker/"), reading)
    assert not payloads.keys() & prod.keys()


def test_obsolete_hours() -> None:
    assert projection([Hour(T, 12, 3)], {T - H, T + H}) == [
        Hour(T - H, 0, 0),
        Hour(T, 12, 3),
        Hour(T + H, 12, 3),
    ]
    assert projection([], {T}) == [Hour(T, 0, 0)]


def test_recovery_after_lost_ack(tmp_path: Path) -> None:
    async def exercise() -> None:
        remote: list[dict[str, Any]] = []
        writes: list[dict[str, Any]] = []

        async def handler(ws: ServerConnection) -> None:
            await ws.send(json.dumps({"type": "auth_required"}))
            auth = json.loads(await ws.recv())
            assert auth == {"type": "auth", "access_token": "synthetic"}
            await ws.send(json.dumps({"type": "auth_ok"}))
            async for data in ws:
                request = json.loads(data)
                result: Any = None
                if request["type"] == "recorder/import_statistics":
                    writes.append(request)
                    row = request["stats"][0]
                    remote[:] = [{**row, "start": 1704067200000}]
                    if len(writes) == 1:
                        return
                else:
                    result = {"water_meter_tracker:dev_water": remote}
                await ws.send(
                    json.dumps(
                        {"type": "result", "success": True, "id": request["id"], "result": result}
                    )
                )

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            settings = Settings(
                ha_enabled=True,
                unit="A",
                ha_token=SecretStr("synthetic"),
                ha_url=f"ws://127.0.0.1:{port}/api/websocket",
            )
            path = tmp_path / "sync.sqlite3"
            engine = open_database(path)
            tracker = Tracker(engine)
            meter = tracker.install("A", "sample", T)
            record = tracker.submit(Reading(meter.id, T, Decimal("74.224"), Source.MANUAL))
            with pytest.raises(ConnectionClosed):
                await synchronize(tracker, settings)
            engine.dispose()
            engine = open_database(path)
            tracker = Tracker(engine)
            await synchronize(tracker, settings)
            assert len(writes) == 1
            tracker.delete(record.id)
            await synchronize(tracker, settings)
            assert len(writes) == 2 and remote[0]["state"] == 0
            with pytest.raises(ValueError, match="bound"):
                await synchronize(tracker, settings.model_copy(update={"unit": "B"}))
            engine.dispose()

    asyncio.run(exercise())


def test_disabled_workers(tmp_path: Path) -> None:
    async def exercise() -> None:
        engine = open_database(tmp_path / "empty.sqlite3")
        async with workers(Tracker(engine), Settings()):
            assert len(asyncio.all_tasks()) == 1
        engine.dispose()

    asyncio.run(exercise())


def test_worker_retries_without_logging_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from water_meter_tracker.integrations import home_assistant

    async def exercise() -> None:
        recovered = asyncio.Event()
        attempts = 0

        async def intermittent(tracker: Tracker, settings: Settings) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise PermissionError(settings.ha_token.get_secret_value())
            recovered.set()

        monkeypatch.setattr(home_assistant, "synchronize", intermittent)
        settings = Settings(
            ha_enabled=True,
            ha_url="ws://127.0.0.1/api/websocket",
            ha_token=SecretStr("synthetic-test-secret"),
            unit="A",
        )
        engine = open_database(tmp_path / "retry.sqlite3")
        async with workers(Tracker(engine), settings):
            await asyncio.wait_for(recovered.wait(), 4)
        engine.dispose()
        assert attempts == 2
        assert "PermissionError" in caplog.text
        assert "synthetic-test-secret" not in caplog.text

    asyncio.run(exercise())


def test_mqtt_secret_file(tmp_path: Path) -> None:
    from water_meter_tracker.integrations.mqtt import credentials

    path = tmp_path / "mqtt.json"
    settings = Settings(mqtt_credentials_file=str(path), mqtt_username="fallback")
    with pytest.raises(FileNotFoundError):
        credentials(settings)
    path.write_text('{"username":"test","password":""}')
    with pytest.raises(ValueError, match="empty_mqtt_credentials"):
        credentials(settings)
    path.write_text('{"username":"test","password":"synthetic-secret"}')
    auth = credentials(settings)
    assert auth and auth.username.get_secret_value() == "test"
    assert auth.password.get_secret_value() == "synthetic-secret"
    assert "synthetic-secret" not in repr(auth)
    path.write_text('{"password":"synthetic-secret"}')
    with pytest.raises(ValidationError) as exc:
        credentials(settings)
    assert "synthetic-secret" not in str(exc.value)


def test_ha_secret_file(tmp_path: Path) -> None:
    from water_meter_tracker.integrations.home_assistant import access_token

    path = tmp_path / "home_assistant.json"
    settings = Settings(
        unit="synthetic",
        ha_enabled=True,
        ha_url="ws://localhost/api/websocket",
        ha_credentials_file=str(path),
        ha_token=SecretStr("fallback"),
    )
    with pytest.raises(FileNotFoundError):
        access_token(settings)
    path.write_text('{"token":""}')
    with pytest.raises(ValueError, match="empty_ha_token"):
        access_token(settings)
    path.write_text('{"token":"synthetic-secret"}')
    assert access_token(settings).get_secret_value() == "synthetic-secret"
    assert "synthetic-secret" not in repr(access_token(settings))
    path.write_text('{"unexpected":"synthetic-secret"}')
    with pytest.raises(ValidationError) as exc:
        access_token(settings)
    assert "synthetic-secret" not in str(exc.value)


def test_cost_delivery(tmp_path: Path) -> None:
    from water_meter_tracker.billing import Charge, CostSource, Cycle, Tariff, Tier
    from water_meter_tracker.billing_store import BillingStore
    from water_meter_tracker.integrations.home_assistant import synchronize_costs

    with pytest.raises(ValidationError):
        Settings(cost_enabled=True)
    with pytest.raises(ValidationError):
        Settings(
            ha_enabled=True,
            ha_url="ws://localhost",
            unit="A",
            ha_token=SecretStr("synthetic"),
            cost_enabled=True,
            cost_statistic_id="water_meter_tracker:dev_water",
        )

    async def exercise() -> None:
        remote: dict[int, dict[str, Any]] = {}
        writes: list[dict[str, Any]] = []
        target = "water_meter_tracker:dev_water_cost"
        connections = 0

        async def handler(ws: ServerConnection) -> None:
            nonlocal connections
            connections += 1
            await ws.send(json.dumps({"type": "auth_required"}))
            assert json.loads(await ws.recv())["access_token"] == "synthetic"
            await ws.send(json.dumps({"type": "auth_ok"}))
            async for data in ws:
                req = json.loads(data)
                result: Any = None
                if req["type"] == "recorder/import_statistics":
                    writes.append(req)
                    for row in req["stats"]:
                        stamp = int(datetime.fromisoformat(row["start"]).timestamp()) * 1000
                        remote[stamp] = {**row, "start": stamp}
                        if len(writes) == 2:
                            return
                    if len(writes) == 1:
                        return
                else:
                    assert req["statistic_ids"] == [target]
                    result = {target: list(remote.values())}
                await ws.send(
                    json.dumps(
                        {"type": "result", "id": req["id"], "success": True, "result": result}
                    )
                )

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            settings = Settings(
                ha_enabled=True,
                unit="A",
                ha_token=SecretStr("synthetic"),
                ha_url=f"ws://127.0.0.1:{port}/api/websocket",
            )
            engine = open_database(tmp_path / "cost.sqlite3")
            store = BillingStore(engine, "A", "main")
            tracker = Tracker(engine)
            meter = tracker.install("A", "sample", T)
            for i in range(3):
                tracker.submit(Reading(meter.id, T + i * 24 * H, Decimal(i), Source.MANUAL))
            store.add_tariff(Tariff("flat", T.date(), 100, (Tier(None, Decimal("1.23")),)))
            key = store.add_cycle(Cycle(T.date(), (T + 24 * H).date()))
            await synchronize_costs(tracker, settings)
            assert connections == 0
            settings.cost_enabled = True
            with pytest.raises(ConnectionClosed):
                await synchronize_costs(tracker, settings)
            await synchronize_costs(tracker, settings)
            await synchronize_costs(tracker, settings)
            assert connections == 2 and len(writes) == 1
            meta = writes[0]["metadata"]
            assert meta["statistic_id"] == target and meta["unit_class"] is None
            assert meta["unit_of_measurement"] == "BRL"
            assert [str(r["sum"]) for r in remote.values()] == ["0.0", "2.23", "3.46"]
            store.record(Charge(CostSource.INVOICE, "i", 1, 125, key))
            from water_meter_tracker.diagnostics import Diagnostics

            with pytest.raises(ConnectionClosed):
                await synchronize_costs(tracker, settings)
            engine.dispose()
            engine = open_database(tmp_path / "cost.sqlite3")
            tracker = Tracker(engine)
            diag = Diagnostics(tracker, settings)
            costs = diag.snapshot()["integrations"]["costs"]
            assert costs["pending_hours"] == 2 and costs["oldest_pending_hour"]
            await synchronize_costs(tracker, settings)
            assert len(writes) == 3
            assert [str(r["state"]) for r in writes[-1]["stats"]] == ["2.48"]
            assert diag.snapshot()["integrations"]["costs"]["pending_hours"] == 0
            assert [str(r["sum"]) for r in remote.values()] == ["0.0", "1.25", "2.48"]
            engine.dispose()

    asyncio.run(exercise())
