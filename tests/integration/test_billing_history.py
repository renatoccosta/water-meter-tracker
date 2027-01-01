from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from water_meter_tracker.billing_history import audit, load_evidence
from water_meter_tracker.consumption import load_usage

HEADER = "source,reference,competence,due,usage_month,start,end,volume_ml,amount_cents,average\n"


def test_preview(tmp_path: Path) -> None:
    path = tmp_path / "evidence.csv"
    path.write_text(
        HEADER + "invoice,i,2025-01,,2024-12,,,1000000,0,1\n"
        "statement,s,2025-01,,,2024-12-30,2024-12-31,1000000,125,0\n"
        "unreadable,u,2025-02,,,,,,,\n"
        "invoice,a,2025-03,,,,,,100,0\ninvoice,b,2025-03,,,,,,150,0\n"
    )
    usage = tmp_path / "usage.csv"
    usage.write_text(
        "statistic_id,unit,start,delta\na,m³,30.12.2024 23:00,0\na,m³,31.12.2024 00:00,1\n"
    )
    report = audit(load_evidence(path), load_usage(usage, ZoneInfo("America/Sao_Paulo")))
    assert report["invoice_subtotals_cents"] == {"2025": 0}
    assert report["periods"][0]["volume_matches"] is None
    invoice, missing, duplicate = report["invoices"]
    assert invoice["average"] and invoice["month_volume_matches"] is None
    assert invoice["comparisons"][0]["difference_cents"] == -125
    assert missing["status"] == "unreadable" and duplicate["status"] == "ambiguous"
    path.write_text(path.read_text() + "invoice,i,2025-01,,,,,,0,0\n")
    with pytest.raises(ValueError, match="duplicate"):
        load_evidence(path)


def test_explicit_decisions(tmp_path: Path) -> None:
    from datetime import date

    from water_meter_tracker.billing_history import review_links

    path = tmp_path / "decisions.csv"
    header = "invoice,amount_cents,decision,source,reference,reason\n"
    report = {
        "coverage_start": date(2024, 1, 1),
        "periods": [],
        "positive_archive_days_ml": {"2024-01-31": 10, "2024-02-01": 1},
        "invoices": [
            dict(
                status="review",
                reference=ref,
                amount_cents=0,
                competence="2024-02",
                usage_month="2024-01",
                month_volume_matches=True,
                average=False,
            )
            for ref in ("i", "j")
        ],
    }
    first = "i,0,confirmed,month,2024-01,printed\n"
    second = "j,0,pending,,,check\n"
    path.write_text(header + first + second)
    result = review_links(report, path)
    assert result["unconfirmed_archive_days"] == ["2024-02-01"]
    for bad in [
        first,
        first + first,
        first + first.replace("i,", "j,"),
        first.replace(",0,", ",1,") + second,
        first.replace("confirmed", "outside") + second,
    ]:
        path.write_text(header + bad)
        with pytest.raises(ValueError):
            review_links(report, path)


def test_partial_zero_baseline_and_cycle(tmp_path: Path) -> None:
    from water_meter_tracker.billing_history import review_links

    path = tmp_path / "e.csv"
    path.write_text(
        HEADER + "invoice,i,2024-01,,2023-12,,,1000000,100,0\n"
        "invoice,j,2024-02,,,,,1000000,150,0\n"
        "statement,s,2024-02,,,2023-12-31,2024-01-01,1000000,150,0\n"
    )
    u = tmp_path / "u.csv"
    u.write_text(
        "statistic_id,unit,start,delta\na,m³,31.12.2023 23:00,0\n"
        + "".join(f"a,m³,01.01.2024 {h:02}:00,{int(h == 8)}\n" for h in range(24))
    )
    zone = ZoneInfo("UTC")
    decisions = tmp_path / "d.csv"
    decisions.write_text(
        "invoice,amount_cents,decision,source,reference,reason\n"
        "i,100,outside,month,2023-12,prior\nj,150,confirmed,statement,s,checked\n"
    )
    report = audit(load_evidence(path), load_usage(u, zone))
    assert review_links(report, decisions)["subtotals_cents"] == {"outside": 100, "confirmed": 150}
    u.write_text(u.read_text().replace("23:00,0", "23:00,1", 1))
    with pytest.raises(ValueError, match="outside"):
        review_links(audit(load_evidence(path), load_usage(u, zone)), decisions)
