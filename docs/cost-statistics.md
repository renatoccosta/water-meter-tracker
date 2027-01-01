# External cost statistics — acceptance plan

Stage 9.7.1 specifies [ADR 0016](decisions/0016-cost-statistics.md). Interval allocation and hourly reconstruction are implemented in development. WebSocket delivery is opt-in; Energy was verified in isolation and subsequently through the production API (9.9.6).
Use synthetic streams, disposable HA and authenticated public APIs only.

## 9.7.2 — Allocation

The [allocation engine](../src/water_meter_tracker/allocation.py) returns
UTC interval-end shares in integer cents, not hourly statistics. Each share
identifies its basis: tariff, volume, fixed fee or closure. The result retains
the selected source and average-billing flag. See [tests](../tests/unit/test_allocation.py).

- Call `allocate_open` for provisional variable increments only.
- Call `allocate_closed` with the reconciled result. Complete estimates supply
  weights and the last reading instant. If all tariff weights vanish, measured
  volumes supply the weights. Without a complete estimate, supply a confirmed
  closing instant and any reliable cycle-local (aware datetime, mL) pairs;
  partial estimates alone cannot establish a closed total. With no usable
  volume, allocate a confirmed charge entirely at closure.
- The nominal fixed component comes from the estimate if available. Supply
  `fixed_cents` for a separately known split. Explicit zero overrides the fee.
  An uncertain split below the fee, unknown closure, ambiguous selection or
  missing amount raises `UnresolvedCost`; never convert it to a zero share.
  The caller must not guess closure times from date-only evidence.


| Scenario | Expected result |
|---|---|
| Variable increment weights 15040, 7520, 9924; selected variable total 31500 cents | 14585, 7292, 9623 cents, exactly 31500 |
| Three equal positive weights and 10000 cents | 3334, 3333, 3333 in chronological order, independent of input order |
| No tariff, reliable volume weights 1:2, charge 900 cents | 300 and 600 cents |
| Fixed fee 2000, variable increments 300 and 700 cents | Open: 1000 exported; closed estimate: 3000 total, including 2000 once at closure |
| Zero volume with confirmed 2000-cent charge and known closure | 2000 at closure, no synthetic reading |
| Average bill without reliable intervals, known closure | Entire selected charge at closure; average flag retained |
| Invoice zero, positive provider charge and estimate | Zero replaces the entire prior allocation, including any fee |
| No usable evidence or conflicting invoices | Explicit unresolved status; no fabricated zero or arbitrary winner |

For every resolved closed cycle, assert nonnegative integer cents and exact
conservation of the selected amount. A replacement baseline adds no consumption
and does not reset tiers. A retroactive intermediate reading may redistribute
costs but must not change a constant selected cycle total.

## 9.7.3 — Hourly reconstruction

[Rebuild](../src/water_meter_tracker/cost_hours.py) all registered cycles from SQLite with
`rebuild_cost_hours(store, zone)`. Optionally pass a trailing `open_cycle` to
include variable estimates through its inclusive end date. Each run replaces
the entire in-memory series; never append it to an earlier result. An unresolved
cycle aborts the rebuild rather than understating subsequent sums. Only observed
hours are returned, including explicit zero shares. `calendar_totals` sums
deltas, not cumulative values. The pure rebuild does not update checkpoints.
See [SQLite scenarios](../tests/integration/test_cost_rebuild.py) and
[hour boundaries](../tests/unit/test_cost_hours.py).

- A cycle with weights 1:2 in December and January and 900 cents billed in
  February contributes 300 and 600 cents to the respective consumption years.
  February has no extra Energy charge. Invoice competence remains February.
- Combine multiple intervals in one hour, preserve distinct UTC hours during
  daylight-saving folds, and never fill unmeasured days with interpolated usage.
- Replace a 1000-cent estimate with a 950-cent provider amount, then a 975-cent
  invoice. With a later unchanged 200-cent cycle, cumulative totals from zero
  must be 1200, 1150 and 1175. Replay and full rebuild must agree exactly.

## 9.7.4 — Local checkpoints

Call [prepare_costs](../src/water_meter_tracker/cost_checkpoints.py) before
each delivery attempt, including retries. Pass the full desired scope: omitting
the open period withdraws previous provisional hours. A SQLite write reservation
keeps evidence stable during reconstruction; no network operations occur under
this lock. Unresolved evidence rolls back preparation: stop and never send a
cached batch. Previously attempted hours that disappear retain a zero delta and
the corrected running total, even if their first acknowledgement was lost.

Only call `confirm_cost` after verifying the remote hour. It accepts repeated
confirmations but rejects superseded revisions. Serialize delivery per target;
local revision checks cannot prevent out-of-order remote writes. [Tests](../tests/integration/test_cost_checkpoints.py)
simulate confirmations, partial progress, restart and corrections. Delivery is disabled by default.

## 9.7.5 — WebSocket delivery (development only)

In an isolated lab, enable HA with synthetic data and set
`WMT_DEV_COST_ENABLED=true` in development Compose. Its default
`WMT_DEV_COST_STATISTIC_ID` is `water_meter_tracker:dev_water_cost`.
The application uses `WMT_COST_ENABLED` and `WMT_COST_STATISTIC_ID`;
production Compose defaults to off and `water_meter_tracker:water_cost`.
Use a dedicated, unused ID distinct from water. Do not enable in production.
Reservations include the HA URL. Run one writer per destination.

A separate task uses the HA credentials and sync interval. It rebuilds closed
cycles and provisional increments through today in the configured timezone.
A zero baseline one hour before the first cost allows the first change to
be measured. Both state and sum are cumulative BRL, serialized as decimals.
The client reads up to 168 pending samples per batch, imports only differences
and verifies state and sum before confirming local revisions. A lost response
therefore triggers readback, not unconditional replay. Already verified rows
are not audited for independent remote edits. No Energy preferences are changed.
See [synthetic WebSocket tests](../tests/integration/test_outputs.py).

## 9.7.6 — Diagnostics and recovery

[Cost diagnostics](diagnostics.md#cost-delivery-development-only) distinguish
unresolved evidence from unverified writes. Automatic preparation rejects
uncovered periods between started cycles, not sparse readings within a cycle.
A failed rebuild leaves the previous checkpoints untouched. The simulated
Recorder test interrupts a two-hour correction after the first write, reopens
SQLite and verifies that only the remaining difference is sent. Worker tests
cover independent water success, sanitized errors and automatic cost recovery.

## 9.7.7 — Isolated Energy results

Passed on ARM64, 2027-01-01. From the repository root run
`sh scripts/statistics/costs.sh`. The [runner](../scripts/statistics/costs.sh)
uses the [disposable Core 2026.12.3 lab](statistics-experiment.md), packaged
WMT client, temporary SQLite, synthetic credentials and Chromium. No host ports,
production settings or Recorder files are used. Images and build cache remain.
The fixture requires a local date on or after 2027-01-01 in America/Sao_Paulo.

[Recorder checks](../scripts/statistics/cost_lab.py) compared changes and
running sums against SQLite at hour, day, month and year granularity after
each replay. The 3 m³ estimate (BRL 10.50) survived inserting, moving and
deleting an intermediate reading. A provider amount (9.50), zero invoice and
corrected invoice (9.75) replaced it in turn. The client deliberately sent
only the first correction, interrupted delivery and reopened SQLite. Retry
restored the full series without duplication. A separate stream verified a
BRL 1.25 fixed fee without volume; incomplete estimates and gaps blocked writes.

| Local consumption day | Volume | Estimated | Final invoice share |
|---|---:|---:|---:|
| 2026-12-31 | 1 m³ | BRL 3.50 | BRL 3.25 |
| 2027-01-01 | 2 m³ | BRL 7.00 | BRL 6.50 |

[Chromium](../scripts/statistics/cost_browser.py) checked both daily totals
with the external cost series selected and automatic pricing off. The chart
plots volume; costs appear in the totals table, not as a separate line.
Monthly and annual figures were checked via the public WebSocket API, not
by navigating those views. This does not validate production history, other
HA versions, retention or long-term drift. Keep production export disabled
until historical reconciliation and an authorized cutover.

![Synthetic January 1 water chart and BRL total](energy-cost-lab.png)

## 9.9.3 — Combined Energy validation

Run `sh scripts/statistics/costs.sh --handoff` from the repository root.
The original command without the flag still runs the 9.7.7 scenarios.
Both use the pinned disposable HA lab, no published ports, ephemeral
credentials, synthetic inputs and the packaged application. The combined
scenario calls the [copy-only importer](billing-history.md#983--copy-only-rehearsal)
before invoking the same WebSocket clients used by the application.

The fixture has 73 archived hours. Its last 3 m³ change covers a 2 m³
provider close on the previous day and 1 m³ carried into the next cycle.
The physical anchor is 14 m³; a later manual reading is 16 m³. The synthetic
tariff charges BRL 3.25 for the first cubic metre and BRL 6.50 thereafter.
The lab checks changes and cumulative sums for both series at hour, day,
month and year resolution via Recorder, with a no-op cost replay at each step.

| Step | Cumulative cost (BRL) |
|---|---:|
| Historical charges plus provisional residual | 12.25 |
| Manual reading across the tier boundary | 25.25 |
| Replace the open estimate with a 15.00 invoice | 24.00 |
| Correct the oldest invoice by 0.25, reopen SQLite and replay | 24.25 |

Chromium checks the following final daily rows in Energy → Water in the
São Paulo timezone. These are synthetic values, not a production tariff.

| Day | Water (m³) | Cost (BRL) |
|---|---:|---:|
| 2026-12-29 | 1 | 3.25 |
| 2026-12-30 | 0 | 6.00 |
| 2026-12-31 | 3 | 3.00 |
| 2027-01-01 | 2 | 12.00 |

On Core 2026.12.3, the cost-only day shows the amount in Totals without a
volume chart. This is expected: the provider close has an estimated accounting
hour, while the original water delta remains on the archive day. Daily cost
divided by daily volume is therefore not a unit price. December totals 4 m³
and BRL 12.25; January totals 2 m³ and BRL 12.00. The UI checks daily rows
and chart visibility; monthly and yearly totals are verified via WebSocket.
This lab does not authorize a production migration or change Energy preferences
outside the disposable instance.

## 9.9.6 — Production cutover

After authorization, back up Energy preferences and deployment settings privately.
Confirm the cost ID is unused and the existing water source has no pricing.
Enable cost sync on the application only. Before linking the series, compare
verified SQLite deltas and cumulative cents against Recorder changes and sums
at hour, day, month and year resolution in the installation timezone.
Recheck preferences for concurrent edits and set only the water source's
`stat_cost`. Read preferences back and compare all sources.

These checks passed on Core 2026.12.3 with WMT 0.3.0. The owner also verified Water totals
in the Energy dashboard. Calendar months can contain multiple closures
or none; the open estimate is provisional. To roll back, restore the prior
water pricing fields without overwriting unrelated changes, disable cost
sync and recreate only the application. This does not erase Recorder history.
