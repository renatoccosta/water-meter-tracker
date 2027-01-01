"""Offline, copy-only rehearsal for reviewed single-delta historical periods."""

import argparse
import json
import sqlite3
from collections import Counter
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .billing import Charge, CostSource, Cycle
from .billing_history import Evidence, load_evidence
from .billing_store import BillingStore
from .cost_hours import calendar_totals, rebuild_cost_hours
from .history import rows, volume
from .persistence import open_database

FIELDS = {"archive_day", "end", "invoice", "support", "amount_cents", "reason", "closing_m3"}


def _annual(months: Counter[str]) -> dict[str, int]:
    result: Counter[str] = Counter()
    for month, value in months.items():
        result[month[:4]] += value
    return dict(sorted(result.items()))


def _apply(
    store: BillingStore, documents: list[Evidence], plan: Path, zone: ZoneInfo
) -> dict[str, Any]:
    with store.engine.connect() as db:
        series, anchor, register = db.exec_driver_sql(
            """
            SELECT h.series,r.measured,r.volume FROM handoffs h JOIN revisions r ON h.anchor=r.id
            WHERE h.unit=? AND h.channel=?
        """,
            store.stream,
        ).one()
        archive = db.exec_driver_sql(
            """
            SELECT start_utc,delta_ml FROM historical_consumption
            WHERE series=? ORDER BY start_utc
        """,
            (series,),
        ).all()
    if not archive or datetime.fromisoformat(anchor).replace(
        minute=0, second=0, microsecond=0
    ) != datetime.fromisoformat(archive[-1][0]):
        raise ValueError("unverified_handoff")

    def local(at: str) -> date:
        return datetime.fromisoformat(at).astimezone(zone).date()

    start = local(archive[0][0])
    positive = [(local(at), ml, at) for at, ml in archive if ml]
    if not positive or positive[0][0] <= start:
        raise ValueError("missing_archive_baseline")
    by_ref = {d.reference: d for d in documents}
    if len(by_ref) != len(documents) or any(d.amount_cents is None for d in documents):
        raise ValueError("ambiguous_evidence")
    linked: dict[str, int | None] = {}
    residual = 0
    expected: dict[int, int] = {}
    details: list[dict[str, Any]] = []
    periods = iter(positive)
    boundary = start
    for line, row in rows(plan, FIELDS, set()):
        invoice = by_ref.get(row["invoice"])
        support = by_ref.get(row["support"])
        if (
            not row["reason"].strip()
            or (row["invoice"] and (not invoice or invoice.source != "invoice"))
            or (row["support"] and (not support or support.source not in {"provider", "statement"}))
            or any(ref in linked for ref in (row["invoice"], row["support"]) if ref)
        ):
            raise ValueError(f"line {line}: invalid link")
        chosen = invoice or support
        if not chosen or str(chosen.amount_cents) != row["amount_cents"]:
            raise ValueError(f"line {line}: stale amount")
        if not row["archive_day"]:
            if (
                not invoice
                or support
                or row["end"]
                or row["closing_m3"]
                or not invoice.usage_month
                or invoice.usage_month > start.strftime("%Y-%m")
                or invoice.usage_month >= positive[0][0].strftime("%Y-%m")
            ):
                raise ValueError("invalid_exclusion")
            linked[invoice.reference] = None
            continue
        day = date.fromisoformat(row["archive_day"])
        end = date.fromisoformat(row["end"])
        sample = next(periods, None)
        if not sample or sample[0] != day or not boundary < end <= day:
            raise ValueError("archive_order")
        ml = sample[1]
        if support and support.end and not boundary < support.end <= day:
            raise ValueError("unrelated_support")
        if row["closing_m3"]:
            if not support or support.end != end or day != local(anchor) or end >= day:
                raise ValueError("invalid_split")
            difference = (Decimal(register) - volume(row["closing_m3"])) * 1000000
            if (
                difference != int(difference)
                or not 0 < difference < ml
                or ml - int(difference) != support.volume_ml
            ):
                raise ValueError("unbalanced_split")
            residual = int(difference)
            ml -= residual
        elif day != end:
            raise ValueError("missing_split")
        if invoice and invoice.volume_ml is not None and invoice.volume_ml != ml:
            raise ValueError("invoice_volume")
        if not invoice and support and (support.end != end or support.volume_ml != ml):
            raise ValueError("unsupported_fallback")
        key = store.add_cycle(Cycle(boundary, end))
        hour = datetime.fromisoformat(sample[2])
        if row["closing_m3"]:
            if not support or support.source != "provider":
                raise ValueError("missing_provider_close")
            # Same date-only convention as the provider adapter; not a meter reading.
            hour = datetime.combine(end, time(12), tzinfo=zone).astimezone(UTC).replace(minute=0)
        store.bind_archive_cost(key, series, sample[2], ml, hour, row["closing_m3"] or None)
        boundary = end
        for item in (invoice, support):
            if item:
                linked[item.reference] = key
        expected[key] = int(row["amount_cents"])
        details.append({**row, "allocated_ml": ml, "source": chosen.source})
    if next(periods, None) or not expected:
        raise ValueError("incomplete_archive")
    for doc in documents:
        if doc.source == "invoice" and doc.reference not in linked:
            raise ValueError("unreviewed_invoice")
        assert doc.amount_cents is not None
        store.record(
            Charge(
                CostSource.INVOICE if doc.source == "invoice" else CostSource.PROVIDER,
                doc.reference,
                1,
                doc.amount_cents,
                linked.get(doc.reference),
                date.fromisoformat(doc.competence + "-01") if doc.competence else None,
                doc.due,
                doc.average,
            )
        )
    invoiced: Counter[str] = Counter()
    consumption: Counter[str] = Counter()
    outside = fallback = 0
    for bill in store.invoices():
        assert bill.competence
        invoiced[bill.competence.strftime("%Y-%m")] += bill.amount_cents
        if bill.cycle_id is None:
            outside += bill.amount_cents
    for key, cycle in store.cycles().items():
        result = store.reconcile(key, zone)
        amount = result.amount_cents
        if amount is None or amount != expected.get(key):
            raise ValueError("selection_mismatch")
        consumption[cycle.end.strftime("%Y-%m")] += amount
        if result.source == CostSource.PROVIDER:
            fallback += amount
    if invoiced.total() - outside + fallback != consumption.total():
        raise ValueError("unbalanced_calendars")
    hours = rebuild_cost_hours(store, zone)
    months, years = calendar_totals(hours, zone)
    if {d.strftime("%Y-%m"): v for d, v in months.items()} != dict(consumption) or {
        str(y): v for y, v in years.items()
    } != _annual(consumption):
        raise ValueError("archive_calendar_mismatch")
    estimated = {at for at, _, flag in store.archive_costs().values() if flag}
    return {
        "hours": [
            {
                "start": h.start.isoformat(),
                "delta_cents": h.delta_cents,
                "total_cents": h.total_cents,
                "estimated": h.start in estimated,
            }
            for h in hours
        ],
        "invoice_months": dict(sorted(invoiced.items())),
        "invoice_years": _annual(invoiced),
        "consumption_months": dict(sorted(consumption.items())),
        "consumption_years": _annual(consumption),
        "outside_cents": outside,
        "provider_only_cents": fallback,
        "selected_cents": consumption.total(),
        "archive_ml": sum(ml for _, ml, _ in positive),
        "unbilled_ml": residual,
        "cycles": details,
    }


def rehearse(
    source: Path,
    destination: Path,
    evidence: Path,
    plan: Path,
    unit: str,
    channel: str,
    zone: ZoneInfo,
) -> dict[str, Any]:
    documents = load_evidence(evidence)
    # Never migrate the supplied snapshot or reuse a pre-existing output.
    with destination.open("xb"):
        destination.chmod(0o600)
    try:
        from contextlib import closing

        with (
            closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original,
            closing(sqlite3.connect(destination)) as copy,
        ):
            original.backup(copy)
        engine = open_database(destination)
        try:
            store = BillingStore(engine, unit, channel)
            if store.cycles() or store.current_charges(None) or store.tariffs():
                raise ValueError("expected_unbilled_snapshot")
            report = _apply(store, documents, plan, zone)
            if report != _apply(store, documents, plan, zone):
                raise ValueError("replay_mismatch")
            with engine.connect() as db:
                if (
                    db.exec_driver_sql("PRAGMA integrity_check").scalar() != "ok"
                    or db.exec_driver_sql("PRAGMA foreign_key_check").first()
                ):
                    raise ValueError("invalid_copy")
            return report
        finally:
            engine.dispose()
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("snapshot", "destination", "evidence", "plan"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--channel", default="main")
    parser.add_argument("--timezone", default="America/Sao_Paulo")
    a = parser.parse_args()
    print(
        json.dumps(
            rehearse(
                a.snapshot,
                a.destination,
                a.evidence,
                a.plan,
                a.unit,
                a.channel,
                ZoneInfo(a.timezone),
            ),
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
