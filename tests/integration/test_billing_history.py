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
