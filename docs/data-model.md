# Stage 2 data model

## Installations

A stable unit key identifies a residence or residential unit. Give simultaneous meters independent channels (default main). Each installation has a serial and a UTC interval including installation and excluding retirement. Neither a serial nor a unit/channel pair can be active twice at once. Register successive installations chronologically. Replacement retires and installs in one transaction. Readings can arrive in any order within an installation.

## Observations

Reading takes meter_id, an aware measured datetime, Decimal volume in m³, Source (MANUAL, HISTORICAL, PROVIDER or DEVICE), optional adapter and external_id, estimated and reset flags and a JSON object string for metadata. Use plain decimal notation with zero to six fractional digits and values from 0 inclusive to 10¹² exclusive. Each decimal place is significant for resolution. 1.200 m³ means 1,200,000 ml with 1,000 ml resolution. No binary float calculations or rounding on ingestion.

SQLite stores accepted revisions including receipt time and normalized UTC measurement time. The current revision has no successor. A deletion marker hides an observation while retaining history. Correct the marker explicitly to restore it. The original identity (installation, source, adapter, external ID) stays fixed. Replaying an identical payload, including precision and metadata string, returns the latest revision even after deletion. A reused nonempty external ID with different data requires explicit correction. Stale competing changes raise Conflict. Rejected submissions roll back and are reported to the caller. There is no rejected-input archive.

## Reconciliation

For the same instant compare the finest reading with each other value rounded to that source's resolution using half-up rounding. Equal-resolution values must agree. Reset flags must agree. Prefer a non-estimated timestamp when precision ties, then order by source, adapter, external ID and metadata. Keep compatible evidence from every source. Distinct instants must be monotonic within a segment. Decreases require an explicit reset or correction.

The first reading in each installation or reset segment adds zero. Preserve the prior chain total. Each subsequent interval ends at its final measurement. Assign its entire delta to that UTC hour. For several observations in one hour emit the last physical state and cumulative sum. Leave empty hours absent. Rebuild from current revisions after edits. No HA state or clock-dependent interpolation is involved.

## Delivery ledger

Migration 0002_statistics adds statistics_targets and statistics_hours to track stream bindings and attempted UTC hours. See [ADR 0009](decisions/0009-delivery.md).

## Historical usage

Revision 0003_consumption adds historical_consumption keyed by series and UTC hour, with original local time, timezone, raw delta, unit, integer millilitres and receipt time. It does not create meter observations. See [ADR 0011](decisions/0011-historical-consumption.md).

## Billing

Migration `0006_billing` adds four empty tables. No production rates, effective
dates or customer records are seeded. Back up before upgrading; restore a
compatible snapshot to roll back. See [billing decisions](billing.md).

- Scope is unit and channel, independent of meter replacement. Calendar dates
  are local dates, not timestamps. Tariffs apply from their inclusive effective
  date until the next version. No prior version means unknown, not free.
- A tariff includes a fixed amount in BRL cents and ordered marginal tiers.
  Empty tiers mean fixed only. Upper bounds in m³ and rates in BRL/m³ are
  decimal strings without rounding. Only the last bound may be open.
- Measurement cycles may share a boundary but cannot overlap. Charges may
  remain unmatched until the cycle is confirmed. Competence uses the first
  day of the reference month; due date is independent.
- Individual charges use integer BRL cents and retain source, stable document
  reference, sequential revision starting at one, UTC receipt time and an
  average-billing flag. Corrections and later links append revisions. Replaying
  identical records is safe; conflicting revisions fail. Allocation and portal
  totals are not stored. See [source selection](billing.md#cycle-reconciliation-94).

## Cost checkpoints

Migration `0007_cost_hours` assigns existing statistics targets the water kind.
A target can belong to only one kind and unit/channel pair. The new
`cost_hours` table keys desired integer-cent changes and cumulative totals by
target and UTC hour. A revision greater than the last verified revision means
pending work. These derived rows never replace original billing evidence.

Migration `0008_archive_costs` binds one reviewed cycle to one unique archived
series/hour, with attributed mL, UTC cost hour, estimated flag and optional
closing register in m³. No charges are copied into the link. Existing databases
receive an empty table; never infer associations from matching months.
