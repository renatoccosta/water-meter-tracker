"""Offline evidence inventory. No links, database writes or network calls."""

import argparse
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from .consumption import Usage, load_usage
from .history import MONTH, rows


@dataclass(frozen=True)
class Evidence:
    source: str
    reference: str
    competence: str
    due: date | None
    usage_month: str
    start: date | None
    end: date | None
    volume_ml: int | None
    amount_cents: int | None
    average: bool


def load_evidence(path: Path) -> list[Evidence]:
    result: list[Evidence] = []
    seen: set[tuple[str, str]] = set()
    for line, r in rows(path, set(Evidence.__annotations__), set()):
        try:
            source = r["source"]
            key = (source, r["reference"].strip())
            if (
                not key[1]
                or key in seen
                or source not in {"invoice", "statement", "provider", "unreadable"}
            ):
                raise ValueError
            seen.add(key)
            for field in ("competence", "usage_month"):
                if r[field] and not re.fullmatch(MONTH, r[field]):
                    raise ValueError
            if source != "provider" and not r["competence"]:
                raise ValueError
            for field in ("volume_ml", "amount_cents"):
                if r[field] and not re.fullmatch("[0-9]{1,18}", r[field]):
                    raise ValueError
            if source == "unreadable":
                if any(
                    r[k]
                    for k in (
                        "amount_cents",
                        "volume_ml",
                        "average",
                        "start",
                        "end",
                        "usage_month",
                        "due",
                    )
                ):
                    raise ValueError
            elif not r["amount_cents"] or r["average"] not in {"0", "1"}:
                raise ValueError
            start, end, due = (
                date.fromisoformat(r[k]) if r[k] else None for k in ("start", "end", "due")
            )
            if source in {"statement", "provider"}:
                if (
                    not start
                    or not end
                    or start >= end
                    or not r["volume_ml"]
                    or r["average"] == "1"
                ):
                    raise ValueError
            elif start or end:
                raise ValueError
            result.append(
                Evidence(
                    source,
                    key[1],
                    r["competence"],
                    due,
                    r["usage_month"],
                    start,
                    end,
                    int(r["volume_ml"]) if r["volume_ml"] else None,
                    int(r["amount_cents"]) if r["amount_cents"] else None,
                    r["average"] == "1",
                )
            )
        except ValueError:
            raise ValueError(f"line {line}: invalid or duplicate evidence") from None
    if not result:
        raise ValueError("empty_evidence")
    return result


def audit(documents: list[Evidence], usage: list[Usage]) -> dict[str, Any]:
    zone = ZoneInfo(usage[0].timezone)
    first = datetime.fromisoformat(usage[0].start_utc).astimezone(zone)
    limit = (datetime.fromisoformat(usage[-1].start_utc) + timedelta(hours=1)).astimezone(zone)
    first_full = first.date() + timedelta(days=int(first.hour != 0))
    daily: Counter[date] = Counter()
    monthly: Counter[str] = Counter()
    for item in usage:
        day = datetime.fromisoformat(item.start_utc).astimezone(ZoneInfo(item.timezone)).date()
        daily[day] += item.delta_ml
        monthly[day.isoformat()[:7]] += item.delta_ml
    invoices: dict[str, list[Evidence]] = defaultdict(list)
    periods: list[dict[str, Any]] = []
    for doc in documents:
        if doc.start and doc.end:
            covered = first_full <= doc.start + timedelta(days=1) and doc.end < limit.date()
            ml = sum(v for d, v in daily.items() if doc.start < d <= doc.end) if covered else None
            periods.append(
                {
                    **asdict(doc),
                    "archive_ml": ml,
                    "volume_matches": ml == doc.volume_ml if covered else None,
                }
            )
        else:
            invoices[doc.competence].append(doc)
    totals: Counter[str] = Counter()
    review: list[dict[str, Any]] = []
    for month, group in sorted(invoices.items()):
        if len(group) != 1 or group[0].amount_cents is None:
            review.append(
                {
                    "competence": month,
                    "status": "ambiguous" if len(group) > 1 else "unreadable",
                    "references": [i.reference for i in group],
                }
            )
            continue
        invoice = group[0]
        amount = invoice.amount_cents
        assert amount is not None
        totals[month[:4]] += amount
        candidates: list[dict[str, Any]] = []
        for other in documents:
            if not other.end or other.amount_cents is None:
                continue
            if other.source == "statement" and other.competence == month:
                basis = "same_reference"
            elif other.source == "provider" and other.end.strftime("%Y-%m") == (
                date.fromisoformat(month + "-01") - timedelta(days=1)
            ).strftime("%Y-%m"):
                basis = "previous_calendar_month"
            else:
                continue
            candidates.append(
                {
                    "reference": other.reference,
                    "basis": basis,
                    "difference_cents": amount - other.amount_cents,
                    "volume_matches": invoice.volume_ml == other.volume_ml
                    if invoice.volume_ml is not None
                    else None,
                }
            )
        archive = None
        if invoice.usage_month:
            opening = date.fromisoformat(invoice.usage_month + "-01")
            following = (opening + timedelta(days=32)).replace(day=1)
            if first_full <= opening and following <= limit.date():
                archive = monthly.get(invoice.usage_month)
        review.append(
            {
                **asdict(invoice),
                "status": "review",
                "archive_month_ml": archive,
                "month_volume_matches": archive == invoice.volume_ml
                if archive is not None and invoice.volume_ml is not None
                else None,
                "comparisons": candidates,
            }
        )
    return {
        "coverage_start": first.date() if daily[first.date()] else first_full,
        "invoice_subtotals_cents": dict(totals),
        "invoices": review,
        "periods": periods,
        "positive_archive_days_ml": {d.isoformat(): v for d, v in daily.items() if v},
    }


def review_links(report: dict[str, Any], path: Path) -> dict[str, Any]:
    """Validate explicit offline decisions, never infer a cycle from a filename."""
    invoices = {i["reference"]: i for i in report["invoices"] if i["status"] == "review"}
    periods = {(p["source"], p["reference"]): p for p in report["periods"]}
    seen: set[str] = set()
    occupied: list[tuple[date, date]] = []
    decisions: list[dict[str, Any]] = []
    totals: Counter[str] = Counter()
    for line, row in rows(
        path, {"invoice", "amount_cents", "decision", "source", "reference", "reason"}, set()
    ):
        ref = row["invoice"]
        invoice = invoices.get(ref)
        status = row["decision"]
        if (
            invoice is None
            or ref in seen
            or str(invoice["amount_cents"]) != row["amount_cents"]
            or status not in {"confirmed", "outside", "pending"}
            or not row["reason"].strip()
        ):
            raise ValueError(f"line {line}: invalid or stale decision")
        seen.add(ref)
        start = end = None
        flags: list[str] = []
        source = row["source"]
        if source == "month":
            month = invoice["usage_month"]
            if not month or row["reference"] != month:
                raise ValueError(f"line {line}: missing printed month")
            first = date.fromisoformat(month + "-01")
            start = first - timedelta(days=1)
            end = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            if invoice["month_volume_matches"] is not True:
                flags.append("unverified_month_volume")
        elif source:
            period = periods.get((source, row["reference"]))
            if period is None:
                raise ValueError(f"line {line}: unknown period")
            start, end = period["start"], period["end"]
            if period["volume_matches"] is not True:
                flags.append("archive_volume")
            if invoice["amount_cents"] != period["amount_cents"]:
                flags.append("amount")
            if invoice["volume_ml"] is not None and invoice["volume_ml"] != period["volume_ml"]:
                flags.append("invoice_volume")
            if invoice["usage_month"] and invoice["usage_month"] != end.strftime("%Y-%m"):
                flags.append("printed_month")
        elif row["reference"] or status != "pending":
            raise ValueError(f"line {line}: missing basis")
        if invoice["average"]:
            flags.append("average")
        if status == "outside" and (
            source != "month" or end is None or end >= report["coverage_start"]
        ):
            raise ValueError(f"line {line}: not outside archive")
        if status == "confirmed":
            if (
                flags
                or start is None
                or end is None
                or any(start < b and end > a for a, b in occupied)
            ):
                raise ValueError(f"line {line}: conflicting or unsupported link")
            occupied.append((start, end))
        totals[status] += invoice["amount_cents"]
        decisions.append(
            {**row, "competence": invoice["competence"], "start": start, "end": end, "flags": flags}
        )
    if seen != set(invoices):
        raise ValueError("incomplete_decisions")
    unmatched = [
        day
        for day in report["positive_archive_days_ml"]
        if not any(a < date.fromisoformat(day) <= b for a, b in occupied)
    ]
    return {
        "decisions": decisions,
        "subtotals_cents": dict(totals),
        "unconfirmed_archive_days": unmatched,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("usage", type=Path)
    parser.add_argument("--timezone", default="America/Sao_Paulo")
    parser.add_argument("--decisions", type=Path)
    args = parser.parse_args()
    report = audit(load_evidence(args.evidence), load_usage(args.usage, ZoneInfo(args.timezone)))
    if args.decisions:
        report["review"] = review_links(report, args.decisions)
    print(json.dumps(report, default=str, indent=2))


if __name__ == "__main__":
    main()
