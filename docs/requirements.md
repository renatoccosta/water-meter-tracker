# Requirements

Stage 0 requires an isolated container and a credential-free GET /health returning HTTP 200 and exactly `{"status":"ok"}`. This tests process liveness only. Stage 2 implements local meter and reading operations. Stage 3 adds optional MQTT and WebSocket delivery. Stage 4 supports authenticated manual REST operations and Home Assistant examples. Stage 6 adds optional Hidroluz polling. Costs remain planned.

- Manage multiple residences, units and meters with physical identifiers, installation and retirement dates. Keep histories separate and retain continuity across explicit meter replacements and resets.
- Combine manual, historical, provider and device observations. Allow dated entries, corrections and deletion with clear validation outcomes. Begin with Home Assistant helpers, scripts and dashboards calling REST. No standalone frontend is planned initially.
- Detect duplicates, precision conflicts and inconsistent values. Report conflicts and retain source evidence. Reprocessing and synchronization must be idempotent.
- Reconcile by measurement time. Given 74.224 m³ on Dec 27 and 76.800 m³ on Jan 5, a late Dec 30 observation of 75.000 m³ must split consumption into 0.776 and 1.800 m³, preserving 2.576 m³.
- Produce rebuildable hourly statistics. Assign each delta to the hour of the ending measurement. Do not interpolate. Correct affected history after edits and recover from interrupted syncs.
- Support fixed and tiered tariffs with effective dates, separate estimates from invoices and validate Energy dashboard support before exporting costs.
- Poll provider adapters for delayed readings. Secure credentials, report communication failures and preserve available leak or continuous-flow alerts. Investigate Hidroluz access before choosing a transport.

## Stage 1 verification

The [isolated experiment](statistics-experiment.md) verifies administrator-only imports, historical replay, corrections, hourly and daily totals, and Energy water and cost selection. See [Stage 3 delivery](integrations.md) for the implemented clients.

## Stage 2 verification

The [core](data-model.md) covers installation boundaries, separate unit and channel histories, backdated readings, exact deltas, reset and replacement baselines, corrections, deletion and concurrent replay. See [ADR 0008](decisions/0008-reconciliation.md) for assumptions and limits.

## Stage 5 verification

[Offline migration](history.md) checks complete hourly exports and supports transactional physical backfills. Reconcile monthly and annual totals before authorizing an Energy source change.

## Operational acceptance

Verify manual entry across SQLite, REST, retained MQTT, HA sensors and hourly
statistics. Test correction and deletion with synthetic data. Keep previous
Energy statistics available for rollback. External backup infrastructure owns
scheduling and retention; operators must verify consistent restores before
upgrades. See [operations](operations.md). Integration diagnostics and tariff
support are separate future stages, not guarantees of the health endpoint.
