# External cost statistics — acceptance plan

Stage 9.7.1 specifies [ADR 0016](decisions/0016-cost-statistics.md). The cases
below are requirements for subsequent stages, not completed integration tests.
Use synthetic streams, disposable HA and authenticated public APIs only.

## 9.7.2 — Allocation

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

- A cycle with weights 1:2 in December and January and 900 cents billed in
  February contributes 300 and 600 cents to the respective consumption years.
  February has no extra Energy charge. Invoice competence remains February.
- Combine multiple intervals in one hour, preserve distinct UTC hours during
  daylight-saving folds, and never fill unmeasured days with interpolated usage.
- Replace a 1000-cent estimate with a 950-cent provider amount, then a 975-cent
  invoice. With a later unchanged 200-cent cycle, cumulative totals from zero
  must be 1200, 1150 and 1175. Replay and full rebuild must agree exactly.

## 9.7.4–9.7.7 — Delivery and isolated verification

- Persist stream ownership and recovery state separately from water. Fail a
  batch mid-write, restart, retry and verify by reading back hourly changes
  and daily sums. Neither replay nor a lost acknowledgement may duplicate costs.
- Check moved and deleted hours, unresolved gaps, partial estimates, zero and
  fixed-only charges. Surface pending/error states without leaking financial
  details in logs. A failed cost delivery must not block water synchronization.
- In disposable HA, select the BRL series beside the water series with automatic
  pricing off. Inspect actual charts and reconcile daily, monthly and annual
  changes against SQLite, including retroactive corrections. Document limitations
  before any production cutover. Never change production preferences in this lab.
