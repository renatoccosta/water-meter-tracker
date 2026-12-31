import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.main import app, lifespan
from water_meter_tracker.services import Tracker

METERS = "/api/v1/meters"
READINGS = METERS + "/1/readings"
INSTALL = {"unit": "sample", "serial": "one", "installed": "2024-01-01T00:00:00Z"}
BASE = {"measured": "2024-12-27T10:00:00-03:00", "volume": "74.224"}


@asynccontextmanager
async def client(path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[AsyncClient]:
    settings = app.state.settings
    monkeypatch.setattr(settings, "database_path", str(path / "api.sqlite3"))
    monkeypatch.setattr(settings, "api_token", SecretStr("synthetic"))
    monkeypatch.setattr(settings, "ha_enabled", False)
    monkeypatch.setattr(settings, "mqtt_enabled", False)
    async with (
        lifespan(app),
        AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer synthetic"},
        ) as http,
    ):
        yield http


def test_manual_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        async with client(tmp_path, monkeypatch) as http:
            meter = (await http.post(METERS, json=INSTALL)).json()
            assert meter["id"] == 1
            assert (await http.get(METERS, params={"unit": "sample"})).json() == [meter]
            first = await http.post(READINGS, json=BASE)
            assert first.status_code == 201 and first.json()["measured"] == "2024-12-27T13:00:00Z"
            retry = await http.post(READINGS, json=BASE)
            assert retry.status_code == 200 and retry.json() == first.json()
            await http.post(READINGS, json={"measured": "2025-01-05T10:00:00Z", "volume": "76.800"})
            middle = {"measured": "2024-12-30T10:00:00Z", "volume": "75.000"}
            await http.post(READINGS, json=middle)
            rows = (await http.get(READINGS)).json()
            assert [row["revision_id"] for row in rows] == [1, 3, 2]
            assert rows[1]["volume"] == "75.000"
            assert (
                await http.put(READINGS + "/3", json={**middle, "volume": "77"})
            ).status_code == 409
            correction = {**middle, "volume": "75.001"}
            updated = await http.put(READINGS + "/3", json=correction)
            assert updated.json()["revision_id"] == 4
            assert (await http.put(READINGS + "/3", json=correction)).json() == updated.json()
            assert (await http.delete(READINGS + "/3")).status_code == 409
            deleted = await http.delete(READINGS + "/4")
            assert deleted.json()["deleted"]
            assert (await http.delete(READINGS + "/4")).json() == deleted.json()
            assert (await http.post(READINGS, json=middle)).json() == deleted.json()
            assert len((await http.get(READINGS)).json()) == 2
            assert len((await http.get(READINGS + "?history=true")).json()) == 5

    asyncio.run(exercise())


def test_manual_boundaries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def exercise() -> None:
        async with client(tmp_path, monkeypatch) as http:
            assert (await http.post(READINGS, json=BASE)).status_code == 404
            await http.post(METERS, json=INSTALL)
            for invalid in (
                {"volume": 1.2},
                {"volume": "-1"},
                {"volume": "1.0000001"},
                {"measured": "2024-01-01T00:00:00"},
                {"measured": "2999-01-01T00:00:00Z"},
                {"source": "DEVICE"},
                {"reset": True},
            ):
                assert (await http.post(READINGS, json={**BASE, **invalid})).status_code == 422
            tracker: Tracker = app.state.tracker
            tracker.submit(
                Reading(1, datetime(2024, 1, 2, tzinfo=UTC), Decimal("1"), Source.DEVICE)
            )
            assert (await http.delete(READINGS + "/1")).status_code == 409
            assert (await http.put(READINGS + "/1", json=BASE)).status_code == 409
            assert (await http.delete(METERS + "/2/readings/1")).status_code == 404
            http.headers.clear()
            assert (await http.get(READINGS)).status_code == 401
            assert (
                await http.post(READINGS, json=BASE, headers={"Authorization": "Bearer bad"})
            ).status_code == 401
            monkeypatch.setattr(app.state.settings, "api_token", SecretStr(""))
            assert (await http.get(READINGS)).status_code == 503
            assert (await http.get("/health")).status_code == 200

    asyncio.run(exercise())


def test_financial_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from water_meter_tracker.billing import Charge, CostSource
    from water_meter_tracker.billing_store import BillingStore

    async def exercise() -> None:
        async with client(tmp_path, monkeypatch) as http:
            root = "/api/v1/billing"
            monkeypatch.setattr(app.state.settings, "unit", "sample")
            assert (
                await http.get(root + "/summary", headers={"Authorization": "bad"})
            ).status_code == 401
            assert (await http.get(root + "/summary")).json()["current_error"] == "missing_cycle"
            await http.post(METERS, json=INSTALL)
            for day, value in [(1, "1"), (2, "3"), (3, "4")]:
                assert (
                    await http.post(
                        READINGS, json={"measured": f"2024-02-0{day}T12:00:00Z", "volume": value}
                    )
                ).status_code == 201
            plan = {
                "name": "test",
                "effective": "2024-01-01",
                "fixed_cents": 50,
                "tiers": [{"upper_m3": v, "rate_brl": "1.2345"} for v in ("2", "4", None)],
            }
            assert (await http.post(root + "/tariffs", json=plan)).json() == plan
            assert (await http.get(root + "/tariffs")).json() == [plan]
            future = {**plan, "effective": "2999-01-01"}
            assert (await http.post(root + "/tariffs", json=future)).status_code == 200
            result = (await http.get(root + "/tariffs/overview")).json()
            assert result["active"] == plan and result["history"] == [future, plan]
            assert (
                await http.post(root + "/tariffs", json={**plan, "fixed_cents": 1})
            ).status_code == 409
            cycle = {"start": "2024-02-01", "end": "2024-02-02"}
            row = (await http.post(root + "/cycles", json=cycle)).json()
            assert row["id"] == 1 and row["amount_cents"] == 297
            assert (await http.get(root + "/cycles")).json() == [row]
            assert (await http.get(root + "/pending")).json()["awaiting_invoice"] == [1]
            assert (await http.get(root + "/cycles/1/preview")).status_code == 404
            store = BillingStore(app.state.tracker.engine, "sample", "main")
            store.record(Charge(CostSource.PROVIDER, "demo", 1, 300, 1))
            store.record(Charge(CostSource.PROVIDER, "demo", 2, 305, 1))
            assert (await http.get(root + "/cycles/1/preview")).json()["amount_cents"] == 305
            history = await http.get(root + "/providers/history", params={"reference": "demo"})
            assert [v["amount_cents"] for v in history.json()] == [300, 305]
            url = root + "/invoices"
            assert (await http.get(url)).json() == []
            invoice = {"reference": "bill", "cycle_id": 1, "amount_cents": 305}
            assert (await http.post(url, json=invoice)).status_code == 200
            assert (await http.post(url, json=invoice)).status_code == 200
            invoice["amount_cents"] = 0
            assert (await http.post(url, json=invoice)).status_code == 409
            assert (await http.put(url + "/2", json=invoice)).status_code == 200
            assert len((await http.get(url)).json()) == 2
            assert (await http.get(root + "/cycles/1")).json()["amount_cents"] == 0
            result = (await http.get(root + "/summary")).json()
            assert result["discrepancies"] == [1] and not result["awaiting_invoice"]
            assert result["current"]["amount_cents"] == 173
            assert result["tier"] == 1 and Decimal(result["remaining_m3"]) == 1
            costs = (await http.get(root + "/costs")).json()
            assert costs["current"]["amount_cents"] == 173
            assert costs["alerts"] == {
                "provider_cycles": [1],
                "discrepancies": [1],
                "awaiting_invoice": [],
                "missing_tariff": False,
                "cycle_start": "2024-02-02",
                "tier": 1,
            }
            last = costs["history"][0]
            assert last["status"] == "discrepancy" and last["difference_cents"] == -305
            assert last["selected_cents"] == 0 and last["volume_ml"] == 2000000
            assert "reference" not in str(costs)
            assert (await http.get(url + "?unit=other")).json() == []
            assert (await http.post(url + "?unit=other", json=invoice)).status_code == 404
            assert (await http.post(url, json={**invoice, "amount_cents": 1.2})).status_code == 422

    asyncio.run(exercise())
