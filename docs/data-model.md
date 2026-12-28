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
