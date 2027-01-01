# Offline billing review (9.8)

This read-only comparison is not an importer. Use a private directory and one
residence/stream per run. Keep source documents, references and reports out
of Git. Do not mount credentials or a production database.

Prepare a UTF-8 CSV with this header and one row per document:

```csv
source,reference,competence,due,usage_month,start,end,volume_ml,amount_cents,average
invoice,i1,2025-02,2025-02-10,2025-01,,,1000000,125,0
statement,s1,2025-02,,,2024-12-31,2025-01-31,1000000,130,0
provider,p1,,,,2024-12-31,2025-01-31,1000000,125,0
unreadable,i2,2025-03,,,,,,,
```

Use a unique source/reference pair. Preserve invoice month, due date, and
explicit consumption month separately. A file month for an unreadable bill
is only an inventory label. Record only individual water/sewer charges in
integer cents and optional volume in mL. Mark average invoices with 1.
Statements and provider summaries require measured dates and volumes.
Use only the consumption component, never shared charges or bill totals.

```sh
umask 077
PYTHONPATH=src uv run --locked python -m water_meter_tracker.billing_history \
  private/evidence.csv private/usage.csv > private/report.json
```

Use the [hourly usage format](history.md), default America/Sao_Paulo.
Annual subtotals exclude unreadable or competing invoices; they are not
consumption totals. Check omitted months against the expected inventory.
Archive comparisons use complete calendar months or complete local days
in (start, end]; partial coverage is unknown. A difference can result from
a shifted reading date, not necessarily incorrect consumption.

For review only, compare statements of the same reference and provider
periods ending in the preceding calendar month. Differences are invoice
minus comparison in cents. These heuristics never authorize a link, even
for equal amounts. Verify original documents, dates, volume, amendments,
average billing and handoff boundaries before selecting one amount per cycle.
The archive contains deltas, not register readings. Do not fabricate physical
baselines or closing timestamps. Rehearse on a copy before any cutover.
