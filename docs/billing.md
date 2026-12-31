# Billing discovery — stage 9.1

These are design inputs, not a production tariff configuration. Keep source
documents, private rates, amounts and account identifiers outside Git.

## Evidence and boundaries

- The condominium invoice is the reference for the individual water/sewer
  amount billed, not proof of payment. Exclude shared-area charges, building
  totals and unrelated fees. Do not add sewer twice.
- Metering statements show a zero fixed component and a marginal two-tier
  schedule with a breakpoint at 15 m³. An above-threshold example supports
  charging only the excess at the higher rate. Do not extrapolate above the
  published upper bound or assume a utility rate applies directly.
- The printed rate calculation, provider statement and invoice can all differ.
  Retain all three, including amendments and source references. Missing values
  are unknown, not zero. Flag discrepancies rather than inferring a discount.
  Distinguish average-based bills from physical readings; never synthesize
  meter readings from invoice amounts.
- Store measurement boundaries, statement reference, invoice competence and
  due date separately. A matching filename month is not sufficient evidence
  for reconciliation. Support unlinked documents and manual confirmation.
  A provider change need not imply a new tariff or a new physical meter.

## Cycle estimates and acceptance examples

Use the approved two-tier statement schedule as the initial configurable
estimate, not a universal default or a confirmed historical effective date.

Use versioned decimal rates per unit and billing cycle. Within a cycle, charge
the difference between cumulative tier costs before and after each reading,
not the first tier on every interval. Recompute affected cycles after edits.
Use exact rational arithmetic and round cumulative BRL cents half up. This is an estimate policy, not a confirmed provider rounding rule.

Synthetic example: BRL 10/m³ through 15 m³ and BRL 22/m³ thereafter.
At 14 m³ the estimate is BRL 140. At 16 m³ it is BRL 172, so the interval
adds BRL 32. Inserting a reading at 15 m³ must preserve the total.
A provider amount of BRL 170 and invoice of BRL 165 must survive recalculation
unchanged. Neither amount is additive to the estimate.

## Read-only discovery and accepted policy

The Hidroluz summary separates consumption charge (Valor Consumo), allocation
(Valor Rateio) and total (Valor Total). Only Valor Consumo is required for
individual billing. Neither allocation nor total proves an amount was invoiced.
Do not assume allocation represents a common-area charge. Match summaries to
physical details by reading date
and volume within the selected account, rejecting ambiguous matches. Historical
provider dates and volumes can differ across sources. Do not join on month alone.

Legacy HA preferences referenced a live unit-price helper, not a dedicated cost
series. That helper is not tariff history. Follow [ADR 0014](decisions/0014-billing.md)
for Energy priority. A replacement explains average billing but does not establish
the physical replacement date. Keep that date unknown unless supported by evidence.

## Open questions

Confirm tariff effective dates, treatment of mid-cycle changes, fractional
rounding, billing adjustments and how to associate average charges with cycles.
Validate hourly cost allocation before enabling Energy export.

## On-demand reconstruction (9.3)

`BillingStore.estimate(cycle_id, zone)` reads current reconciled points without
writing charges. The last reading on the opening local date is the baseline.
Include deltas on (start, end], with no interpolation. A missing opening
reading blocks calculation; a missing closing reading yields a partial estimate
through the last available point. A closing reading indicates date coverage,
not invoice confirmation. Reset and replacement baselines add zero usage;
they do not restart tiers or recover unmeasured consumption.

The opening tariff applies once, including its fixed fee. A version starting
on the closing date applies to the next cycle. Reject missing rates, changes
strictly inside the cycle and usage beyond a bounded schedule. Incremental
costs exclude the fixed fee and telescope to the rounded variable total.
Corrections are visible on the next call; no stored invoice is changed.

## Cycle reconciliation (9.4)

`BillingStore.reconcile(cycle_id, zone)` selects a single individual charge.
An explicit cycle link confirms a match, including average-based invoices.
Only the latest revision per stream, source and reference counts, even when
it moves or removes a link. Use `current_charges(None)` for unmatched evidence.
No month-based inference or automatic document matching is performed.

A unique invoice overrides provider charges, which override the current
on-demand estimate. Stored estimate snapshots never override recomputation.
Zero is valid. Missing estimates carry a reason and do not block matched
documents. Multiple references at the highest available priority block
selection, even for equal amounts. Lower-priority ambiguity is reported but
does not displace a unique invoice.

Signed differences in cents compare invoice minus provider and selected
document minus estimate. Missing or ambiguous operands yield no difference;
partial estimates are not compared to full charges. Reconciliation is read-only
and does not change consumption, publish statistics or allocate hourly costs.
