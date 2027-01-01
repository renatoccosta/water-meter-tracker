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

## Explicit offline decisions (9.8.2)

Pass `--decisions private/decisions.csv` to the same command to validate a
review alongside the inventory. Example for the readable invoice above:

```csv
invoice,amount_cents,decision,source,reference,reason
i1,125,pending,statement,s1,Invoice differs from statement
```

Include each unique readable invoice once. Copy its exact reference and
individual cents. Unreadable and competing documents remain separate in
the inventory. The reason is mandatory. Use:

- `confirmed`: choose `month` plus the printed YYYY-MM for a complete
  matching monthly volume, or `statement` / `provider` plus an explicit
  evidence reference for a matching period. Confirmed periods cannot overlap.
  A month is an accounting bucket, not a physical measurement date.
- `outside`: a printed consumption month before archive coverage. A partial
  first day with only zero deltas is not evidence of prior consumption.
- `pending`: propose a basis or leave both source and reference empty.
  Keep average billing, conflicting amounts, dates or volumes here until
  reviewed. Flags describe discrepancies, not adjustments. A provider
  amount never replaces or supplements a billed amount in these subtotals.

Inspect decision subtotals and unconfirmed positive archive days. A day
without a confirmed link is not proof that a charge is missing. Never
convert it into a zero invoice. Confirmed here means checked for the offline
review only: no cycle, physical reading, Energy hour or database row is
created. Pending exceptions need explicit resolution before rehearsal.

## 9.8.3 — Copy-only rehearsal

Run the [rehearsal](../src/water_meter_tracker/billing_rehearsal.py) offline
against a private, verified pre-billing SQLite snapshot with an archive handoff.
Never run workers against the output. The source opens read-only; the destination
must not exist. Only the copy is migrated. Use a private directory and umask 077.

```sh
PYTHONPATH=src uv run --locked python -m water_meter_tracker.billing_rehearsal \
  private/snapshot.sqlite3 private/trial.sqlite3 private/evidence.csv \
  private/plan.csv --unit example > private/trial.json
```

This separate plan records the final reviewed choices, not automatic matches
from the inventory. Use globally unique evidence references and this header:

```csv
archive_day,end,invoice,support,amount_cents,reason,closing_m3
2025-01-31,2025-01-31,i1,s1,125,Individual invoice takes priority,
```

- Supply one ordered row per positive archive delta (one per cycle), with
  local ISO dates. Accounting boundaries start on the archive baseline day.
  Retain posted dates even where a calendar month has two closures.
- List earlier invoices with empty dates and no support. They count only
  toward invoice competence. A provider-only row requires matching volume
  and end date. Preserve average billing and keep unused evidence unlinked.
- For a documented earlier close inside the final archive delta, supply
  the provider register in m³ and matching period. The difference from the
  handoff register must balance exactly. Leave that residual unpriced.
- The report compares invoice competence against selected cycle-end costs,
  in integer cents. It includes no post-handoff usage. Replay, SQLite
  integrity and foreign keys must pass. Keep evidence, plan and report
  together for provenance and review.

## 9.9.1 — Historical hours

Re-run the rehearsal on a fresh copy. The report now includes sparse UTC
`hours` with integer-cent changes, cumulative totals and an estimated-time
marker. Rebuilding uses persisted [archive links](decisions/0017-archive-costs.md),
not the CSV. Both local monthly and annual sums must equal the cycle-end
calendar on each pass. Existing rehearsal copies are not linked automatically.

The isolated replay matched both calendars without changing water history.
The archive-only report stops at the reviewed close. Do not deploy this copy.

## 9.9.2 — Residual handoff

The first cycle following a split starts at the reviewed provider close.
The protected anchor already belongs to archived water, so its physical
delta remains zero. For billing only, the anchor contributes the remaining
archive volume at its measured hour. Later increments continue through the
same tariff tiers. An open projection requires a valid tariff and excludes
the fixed fee. When an invoice replaces the estimate, all shares (including
the residual) are rebuilt, not added to the invoice. Without pricing, a closed
document can use the same measured volumes for proportional allocation.

A mismatch between the protected baseline, archived split and closing register
blocks reconstruction with `invalid_archive_handoff`. Check the reviewed
evidence and restore a consistent copy rather than editing readings. A later
cycle cannot skip the handoff. No new meter observations are created.

Offline verification used a throwaway copy and synthetic tier rates, not a
production price schedule. [Regression tests](../tests/integration/test_billing_rehearsal.py)
cover replay, tier crossing, corrections, replacement, missing tariff fallback,
the next cycle and unchanged water statistics. Combined HA validation is separate.
