# Roadmap

0. **Bootstrap** — health endpoint, reproducible checks, isolated Compose configurations, documentation and workflow definitions.
1. **External statistics experiment** — completed on Core 2026.12.3. See [results](statistics-experiment.md). Verify WebSocket authentication, permissions and schema. Insert synthetic historical hours, replay and correct them, inspect time boundaries and verify water and cost selection in Energy. Record versions, results and limitations in ADR 0003.
2. **Core** — completed. See the [data model](data-model.md) and [ADR 0008](decisions/0008-reconciliation.md).
3. **HA integration** — completed. See [outputs and verification](integrations.md) and [ADR 0009](decisions/0009-delivery.md).
4. **Manual entry** — completed. See [REST and Home Assistant examples](manual-entry.md).
5. **History** — import from January 2024 with approval. Compare monthly and annual totals before switching Energy sources. Preserve previous statistics through validation.
6. **Hidroluz** — evaluate official and internal APIs, scraping and browser automation. Document constraints and implement an isolated polling adapter with reconciliation.
7. **First release** — review security and docs, verify clean installation on ARM64 and AMD64, prepare authorized GHCR publication and separately approved production rollout.
