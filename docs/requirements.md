# Requirements

Stage 0 requires an isolated container and a credential-free GET /health returning HTTP 200 and exactly `{"status":"ok"}`. This tests process liveness only. Stage 2 implements local meter and reading operations. Stage 3 adds optional MQTT and WebSocket delivery. Stage 4 supports authenticated manual REST operations and Home Assistant examples. Stage 6 adds optional Hidroluz polling. Billing storage, cycle estimates and on-demand reconciliation are available in development.

- Manage multiple residences, units and meters with physical identifiers, installation and retirement dates. Keep histories separate and retain continuity across explicit meter replacements and resets.
- Combine manual, historical, provider and device observations. Allow dated entries, corrections and deletion with clear validation outcomes. Begin with Home Assistant helpers, scripts and dashboards calling REST. No standalone frontend is planned initially.
- Expose all user-facing operations and dashboard data via [versioned REST](decisions/0015-interface-api.md). HA and MQTT must not be required to use the financial API.
- Detect duplicates, precision conflicts and inconsistent values. Report conflicts and retain source evidence. Reprocessing and synchronization must be idempotent.
- Reconcile by measurement time. Given 74.224 m³ on Dec 27 and 76.800 m³ on Jan 5, a late Dec 30 observation of 75.000 m³ must split consumption into 0.776 and 1.800 m³, preserving 2.576 m³.
- Produce rebuildable hourly statistics. Assign each delta to the hour of the ending measurement. Do not interpolate. Correct affected history after edits and recover from interrupted syncs.
- Support fixed and tiered tariffs with effective dates, separate estimates from invoices and validate Energy dashboard support before production cost export.
- Preserve [provider amounts and individual invoices](billing.md) independently from calculated estimates. Keep common-area charges out of individual usage costs.
- Import Hidroluz individual consumption charges from the same polling response, matching date and volume. Never persist allocation or portal totals.
- Select one individual cost per matched cycle: reconciled invoice, then provider consumption charge, then estimate. Never add allocation or enable parallel HA pricing. See [ADR 0014](decisions/0014-billing.md).
- Attribute [external water costs](decisions/0016-cost-statistics.md) to consumption hours, preserving exact cycle totals and correcting original periods. Keep invoice competence separate.
- Carry a verified archive remainder into the following billing cycle exactly once without adding it to physical water statistics.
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
upgrades. See [operations](operations.md). Integration diagnostics are independent of liveness. Tariff management via API remains planned.

## Stage 8 decisions (implemented, not deployed)

- Poll Hidroluz daily at a configurable local wall-clock time in the selected
  timezone. Restarting the process must not shift the daily schedule. Use 08:00 in America/Sao_Paulo for the reference deployment.
- Mark the register stale once 35 days have elapsed since the latest effective
  measurement across sources. A successful poll with no new reading does not
  reset its age. Distinguish missing readings from a fresh measurement.
- Publish diagnostic signals for Home Assistant automations. Home Assistant
  owns alert delivery; Tracker does not send user notifications.
- Provide a dashboard action for an on-demand Hidroluz poll through the
  authenticated API. Use the same ingestion and deduplication rules as scheduled
  polling, prevent overlapping requests and preserve the next daily slot.
