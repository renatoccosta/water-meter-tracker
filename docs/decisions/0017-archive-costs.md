# ADR 0017 — Historical cost hours without physical readings

Status: Accepted for offline reconstruction. No production cutover.

## Context

A reviewed archive holds hourly usage changes, not physical meter readings.
A final change can include consumption beyond a documented provider close.
Neither invoice competence nor a later physical baseline establishes that
close's time of day.

## Decision

For the reviewed single-positive-delta cycles, persist the source hour, volume
assigned to the cycle and cost hour. Re-select the current document on each
rebuild. Assign the whole selected amount once, including any fee. Do not
reprice an archive using a physical estimate or infer links for legacy rows.

For a validated final split with a provider index and date only, use the
provider adapter's local noon convention as an **estimated accounting hour**
(bucketed in UTC), never as an observed time. Keep the original delta, closing
index and marker. Reject ambiguous amounts or a timezone placing the cost
on another date. A residual is not a second billed event.

## Consequences

The historical projection can be replayed from SQLite after invoice corrections.
It does not interpolate consumption or modify the water series. Multi-delta
historical cycles are not supported by this import path. The residual belongs only to the cycle starting on the reviewed close date.
It replaces the physical baseline's zero delta for pricing, not water accounting.
Validate it independently as both archived minus allocated mL and anchor
register minus closing register. Reject inconsistent anchors or a cycle gap.
Use the same interval for progressive estimates and volume-based fallback.
Later cycles use ordinary physical deltas. Production remains disabled.
