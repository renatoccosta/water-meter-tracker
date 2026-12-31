# ADR 0014 — Reconcile individual water charges by billing cycle

Status: Accepted

## Context

A tariff estimate, a metering provider's statement and a condominium invoice
can disagree even when the measured volume agrees. Meter replacement may
lead to average-based billing. A single live unit price cannot explain these
adjustments or progressive rates.

## Decision

Keep estimates, provider amounts and billed charges independent, with provenance.
For each confirmed cycle select one individual amount for Energy: reconciled
invoice first, then matched provider consumption charge, then estimate. Zero
is a valid amount. Unknown is not zero. Keep unmatched evidence for review.
Never combine a full-cycle charge with incremental estimates for the same cycle.

## Consequences

Rebuild affected costs when a higher-priority source arrives or is corrected.
Never change physical readings to explain a financial difference. Do not use
HA automatic pricing alongside external costs. Hourly allocation of adjustments
and handling of ambiguous cycle boundaries require validation before export.
