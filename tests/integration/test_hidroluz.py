import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from water_meter_tracker.billing import CostSource
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.config import Settings
from water_meter_tracker.domain import Reading, Source
from water_meter_tracker.integrations.hidroluz import Outcome, PortalError, fetch, ingest, parse
from water_meter_tracker.persistence import open_database
from water_meter_tracker.services import Tracker

HEAD = """<table><thead><tr><th>Período</th><th>Localização</th><th>Nº hidrômetro</th>
<th>Indice Anterior</th><th>Indice Atual</th><th>Consumo</th>
<th>Fluxo Contínuo</th></tr></thead><tbody>"""
ROW = """<tr><td>01/01/24 <a> a </a> 02/01/24</td><td>sample</td><td> ABC </td>
<td>10 m³</td><td>11,250m³</td><td>1,250m³</td><td>SIM</td>"""
END = "</tbody></table>"
PAGE = HEAD + ROW + ROW + END


def test_details_and_duplicates() -> None:
    data = parse(PAGE)
    assert len(data) == 1
    item = data[0].observation(5)
    assert item.volume == Decimal("11.250") and item.resolution_ml == 1000
    assert item.measured == datetime(2024, 1, 2, 15, tzinfo=UTC)
    assert item.estimated and item.source == Source.PROVIDER
    assert json.loads(item.metadata)["continuous_flow"] is True


@pytest.mark.parametrize(
    "html",
    [
        "<form>Login</form>",
        PAGE.replace(">1,250m³", ">2m³"),
        PAGE.replace("SIM", "NÃO", 1),
        PAGE.replace("Indice Atual", "Total"),
        PAGE.replace("02/01/24", "31/02/24"),
        PAGE.replace("SIM", "?"),
    ],
)
def test_reject_untrusted_layout(html: str) -> None:
    with pytest.raises(PortalError):
        parse(html)


def test_login_transport(tmp_path: Path) -> None:
    secret = tmp_path / "credentials.json"
    secret.write_text(json.dumps({"login": "test", "senha": "synthetic"}))

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://www.hidroluzportal.com.br/Controle?cmd=logar"
        assert request.content == b"login=test&senha=synthetic"
        return httpx.Response(
            200,
            headers={"Content-Type": "text/html;charset=ISO-8859-1"},
            content=PAGE.encode("latin1"),
        )

    assert asyncio.run(fetch(secret, httpx.MockTransport(respond))) == parse(PAGE)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(
            fetch(
                secret,
                httpx.MockTransport(
                    lambda _: httpx.Response(302, headers={"Location": "https://example.org"})
                ),
            )
        )


def test_backfill_replay_conflict_and_serial(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    engine = open_database(tmp_path / "sample.db")
    tracker = Tracker(engine)
    settings = Settings(unit="lab")
    meter = tracker.install("lab", "ABC", datetime(2024, 1, 1, tzinfo=UTC))
    for day, value in [(1, "10.000"), (3, "14.000")]:
        tracker.submit(
            Reading(meter.id, datetime(2024, 1, day, 15, tzinfo=UTC), Decimal(value), Source.MANUAL)
        )
    data = parse(PAGE)
    assert ingest(tracker, settings, data) == Outcome(added=1)
    assert "continuous flow" in caplog.text
    assert ingest(tracker, settings, data) == Outcome(repeated=1)
    assert [p.delta_ml for p in tracker.points("lab")] == [0, 1250000, 2750000]
    revised = parse(PAGE.replace("1,250", "1,500"))
    assert ingest(tracker, settings, revised) == Outcome(conflicts=1)
    assert len(tracker.history(meter.id)) == 3
    with pytest.raises(PortalError, match="serial_not_found"):
        ingest(tracker, settings, parse(PAGE.replace("ABC", "XYZ")))
    engine.dispose()


def test_pre_installation_is_skipped(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "sample.db")
    tracker = Tracker(engine)
    tracker.install("lab", "ABC", datetime(2024, 1, 3, tzinfo=UTC))
    assert ingest(tracker, Settings(unit="lab"), parse(PAGE)) == Outcome(skipped=1)
    assert not tracker.points("lab")
    engine.dispose()


def test_worker_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from water_meter_tracker.integrations import hidroluz, workers

    async def exercise() -> None:
        engine = open_database(tmp_path / "worker.db")
        tracker = Tracker(engine)
        tracker.install("sample", "ABC", datetime(2024, 1, 1, tzinfo=UTC))
        attempts = 0

        async def simulated(path: Path) -> list[hidroluz.Period]:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("secret-placeholder")
            return parse(PAGE)

        monkeypatch.setattr(hidroluz, "fetch", simulated)
        settings = Settings(unit="sample", hidroluz_enabled=True)
        async with workers(tracker, settings) as diag:
            async with asyncio.timeout(5):
                for attempt in range(3):
                    diag.request.set()
                    while diag.request.is_set():
                        await asyncio.sleep(0.02)
                    result = diag.snapshot()["integrations"]["hidroluz"]
                    assert result["status"] == ("ERROR" if attempt == 0 else "OK")
                    assert result["consecutive_failures"] == int(attempt == 0)
                assert attempts == 3
                result = diag.snapshot()["integrations"]["hidroluz"]
                assert result["added"] == 0 and result["last_import"]
        assert len(tracker.observations(1)) == 1
        assert "secret-placeholder" not in caplog.text
        engine.dispose()

    asyncio.run(exercise())


def test_automatic_binding_preserves_history(tmp_path: Path) -> None:
    db = tmp_path / "binding.db"
    engine = open_database(db)
    tracker = Tracker(engine)
    start = datetime(2024, 1, 3, tzinfo=UTC)
    meter = tracker.install("unit", "serial-pending", start)
    anchor = tracker.submit(Reading(meter.id, start, Decimal("12"), Source.HISTORICAL))
    settings = Settings(unit="unit")
    periods = parse(PAGE.replace("ABC", "00123"))
    assert ingest(tracker, settings, periods) == Outcome(skipped=1)
    engine.dispose()
    engine = open_database(db)
    tracker = Tracker(engine)
    bound = tracker.install("unit", "serial-pending", start)
    assert bound.id == meter.id and bound.serial == "00123"
    assert tracker.history(bound.id) == [anchor]
    assert ingest(tracker, settings, periods) == Outcome(skipped=1)
    with pytest.raises(PortalError, match="meter change"):
        ingest(tracker, settings, parse(PAGE))
    assert tracker.meters("unit") == [bound]
    engine.dispose()


def test_pending_serial_requires_unique_match(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "serial.db")
    tracker = Tracker(engine)
    at = datetime(2024, 1, 1, tzinfo=UTC)
    first = tracker.install("unit", "serial-pending", at)
    second = tracker.install("other", "serial-pending", at)
    settings = Settings(unit="unit")
    rows = parse(PAGE)
    with pytest.raises(PortalError, match="multiple_serials"):
        ingest(tracker, settings, rows + parse(PAGE.replace("ABC", "XYZ")))
    assert tracker.meters("unit") == [first]
    assert not tracker.history(first.id)
    assert ingest(tracker, settings, rows) == Outcome(added=1)
    assert ingest(tracker, settings, rows) == Outcome(repeated=1)
    assert tracker.meters("unit")[0].serial == "ABC"
    with pytest.raises(PortalError, match="serial_already_assigned"):
        ingest(tracker, Settings(unit="other"), rows)
    assert tracker.meters("other") == [second]
    assert not tracker.history(second.id)
    engine.dispose()


def test_portal_iso_dates_and_decimal_indices() -> None:
    html = (
        PAGE.replace("01/01/24", "2024-01-01")
        .replace("02/01/24", "2024-01-02")
        .replace("10 m³", "10.0 m³")
        .replace("1,250", "1.250")
    )
    assert parse(html) == parse(PAGE)
    with pytest.raises(PortalError, match="invalid_period"):
        parse(html.replace("2024-01-02", "2024-02-31"))


SUMMARY = """<table><tr><th>Data Leitura</th><th>Dias<br>Lidos</th><th>Consumo<br/>em M³</th>
<th>Consumo Diário<br>em M³</th><th>Valor Consumo</th><th>Valor Rateio</th>
<th>Valor Total</th><th>Detalhes do<br>Consumo</th></tr>
<tr><td>2024-01-02</td><td>1</td><td>1.25 m³</td><td>1.25 m³</td>
<td>12.30</td><td>5.00</td><td>17.30</td><td></td></tr></table>"""


def test_financial_replay(tmp_path: Path) -> None:
    engine = open_database(tmp_path / "water.db")
    tracker = Tracker(engine)
    tracker.install("lab", "ABC", datetime(2024, 1, 1, tzinfo=UTC))
    settings = Settings(unit="lab")
    store = BillingStore(engine, "lab", "main")

    def run(summary: str) -> Outcome:
        return ingest(tracker, settings, parse(summary + PAGE))

    assert run("") == Outcome(added=1)
    assert run(SUMMARY + SUMMARY) == Outcome(repeated=1)
    assert run(SUMMARY.replace("5.00", "9.00")) == Outcome(repeated=1)
    (key,) = store.cycles()
    (charge,) = store.current_charges(key)
    assert charge.amount_cents == 1230 and charge.revision == 1
    assert run(SUMMARY.replace("12.30", "0,00")) == Outcome(repeated=1)
    assert store.reconcile(key, ZoneInfo("UTC")).amount_cents == 0
    assert run(SUMMARY.replace("1.25", "9.25")).conflicts == 1
    assert [c.amount_cents for c in store.history(CostSource.PROVIDER, charge.reference)] == [
        1230,
        0,
    ]
    engine.dispose()


@pytest.mark.parametrize("amount", ["1.001", "-2", "", "NaN", "1e2"])
def test_invalid_charge_preserves_reading(amount: str) -> None:
    (period,) = parse(PAGE + SUMMARY.replace("12.30", amount))
    assert period.billing_conflict and period.amount_cents is None
    assert period.observation(1) == parse(PAGE)[0].observation(1)


def test_ambiguous_summary() -> None:
    assert parse(SUMMARY + SUMMARY.replace("12.30", "12.31") + PAGE)[0].billing_conflict
    assert all(p.billing_conflict for p in parse(SUMMARY + PAGE + PAGE.replace("ABC", "XYZ")))
