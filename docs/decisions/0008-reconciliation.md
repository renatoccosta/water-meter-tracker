# ADR-0008 — Exact observations and rebuildable consumption

**Accepted for Stage 2**

## Context

Multiple sources may report different resolutions or deliver an observation after a correction. A physical register can restart while a household's consumption history continues.

## Decision

Store the decimal m³ representation as text so SQLite cannot round it or drop trailing zeros. Calculate with integer millilitres. Integer litres would lose sub-litre measurements. Reject finer inputs. Retain every accepted revision and link its successor, including deletion markers. Serialize writes with BEGIN IMMEDIATE. Reject inconsistent changes atomically with an explicit error.

Rebuild each unit and channel in effective time order. At one instant choose the finest compatible value using the [precision policy](../data-model.md). Begin a fresh measurement baseline at each replacement or explicit reset and carry the accumulated consumption forward.

## Consequences

Rebuilding the complete timeline is simple to verify and supports backfills. It costs a sort of the history per rebuild and may need incremental processing for frequent device samples. Gaps around meter changes are unknown. Do not infer unobserved usage. Validate source-specific rounding before onboarding a provider. This decision does not define transport or tariffs.
