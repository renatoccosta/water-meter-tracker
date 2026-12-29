# Roadmap

0. **Bootstrap** — health endpoint, reproducible checks, isolated Compose configurations, documentation and workflow definitions.
1. **External statistics experiment** — completed on Core 2026.12.3. See [results](statistics-experiment.md). Verify WebSocket authentication, permissions and schema. Insert synthetic historical hours, replay and correct them, inspect time boundaries and verify water and cost selection in Energy. Record versions, results and limitations in ADR 0003.
2. **Core** — completed. See the [data model](data-model.md) and [ADR 0008](decisions/0008-reconciliation.md).
3. **HA integration** — completed. MQTT entities and the development statistic were visually confirmed in Home Assistant. See [outputs and verification](integrations.md) and [ADR 0009](decisions/0009-delivery.md).
4. **Manual entry** — completed. See [REST and Home Assistant examples](manual-entry.md).
5. **History** — offline import and reconciliation implemented with a tested physical baseline. [Energy handoff](history.md) awaits independent source validation and an approved cutover.
6. **Hidroluz** — [polling adapter](hidroluz.md) implemented and checked offline. Live login, serial binding and replay verified with disposable storage.
7. **First release** — [preparation in progress](release.md). Native AMD64 and ARM64 CI passed, including clean runtime checks. Residual risks [reviewed](security.md); native scans required in CI. GHCR publication and production rollout remain separate approvals.
