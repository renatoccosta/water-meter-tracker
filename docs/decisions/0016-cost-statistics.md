# ADR 0016 — Attribute individual water costs to consumption hours

Status: Accepted (policy, stage 9.7.1). Development export is opt-in; production validation is pending.

## Context

Measurement, invoice competence and payment may fall in different months or
years. [ADR 0014](0014-billing.md) selects one individual cycle amount. The
provider need not disclose how it apportioned that charge. WMT's distribution
is an accounting attribution, not a reconstruction of the provider's formula.

## Decisions

1. **Weight by marginal tariff cost.** Use the reconciled consumption chain,
   including explicit resets and meter replacements. Assign each interval to
   the hour of its final reading, without interpolation. For closed cycles,
   allocate the selected variable amount in proportion to the nonnegative
   variable cost increments from the progressive engine. Never apply the
   final marginal rate to the entire volume. If tariff weights are unavailable
   or sum to zero, use reliable measured volume increments instead.
2. **Correct the original hours.** Replace estimates with matched provider
   charges, then reconciled invoices. Rebuild affected cycles and all dependent
   cumulative sums after corrections, including moved or removed readings.
   Do not post a catch-up charge or credit in the receipt hour. Preserve
   evidence and physical consumption independently.
3. **Recognize the fixed fee once at cycle close.** Exclude it from interval
   weights. While open, export only estimated variable increments, even if
   the dashboard estimate already includes the fee. When a valid charge
   exists without usable consumption (including average billing without
   reliable readings), attribute it to closure without inventing volume.
4. **Keep two calendars.** Energy follows consumption hours; Invoicing follows
   invoice competence, not payment date. Group hours in the configured local
   timezone and store aware UTC instants. Compare totals over identical
   cycles, not necessarily the same calendar months or years.
5. **Publish one external BRL cost series** per stream, separate from volume:
   `water_meter_tracker:water_cost` in production and
   `water_meter_tracker:dev_water_cost` in development by default. Use hourly
   cumulative sums rebuilt from SQLite. No automatic HA unit pricing, duplicate
   source-specific cost series, shared allocation, fines or interest.

## Exact allocation

For a nonnegative variable target V in cents and integer weights w with
positive total W, compute each base and remainder with divmod(V × w, W).
Distribute the remaining cents one per interval in descending remainder order,
breaking ties by earliest UTC reading instant. Aggregate into hours **after**
allocation. For example, BRL 100 split evenly becomes 33.34, 33.33, 33.33.
Treat an explicit zero as zero, not as missing. Never create negative weights
or a negative variable balance.

## Consequences and unresolved cases

A missing amount or competing highest-priority documents block the affected
cycle; do not silently export zero or mark stale remote data as verified.
Before enabling publication, validate gap handling, neutralization of old
points, and HA display of cost-only hours. Define how to identify the closing
hour for date-only evidence without a closing reading and how to apportion
a nonzero charge below a nominal fixed fee when the actual split is unknown.
Do not guess those cases. See [acceptance checks](../cost-statistics.md).
