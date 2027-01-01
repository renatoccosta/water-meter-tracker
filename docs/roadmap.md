# Roadmap

0. **Bootstrap** — health endpoint, reproducible checks, isolated Compose configurations, documentation and workflow definitions.
1. **External statistics experiment** — completed on Core 2026.12.3. See [results](statistics-experiment.md). Verify WebSocket authentication, permissions and schema. Insert synthetic historical hours, replay and correct them, inspect time boundaries and verify water and cost selection in Energy. Record versions, results and limitations in ADR 0003.
2. **Core** — completed. See the [data model](data-model.md) and [ADR 0008](decisions/0008-reconciliation.md).
3. **HA integration** — completed. MQTT entities and the development statistic were visually confirmed in Home Assistant. See [outputs and verification](integrations.md) and [ADR 0009](decisions/0009-delivery.md).
4. **Manual entry** — completed. See [REST and Home Assistant examples](manual-entry.md).
5. **History** — completed. Archive totals and physical handoff verified. [Energy cutover](history.md) confirmed visually without automated pricing; prior statistics retained.
6. **Hidroluz** — [adapter](hidroluz.md) deployed. Login, automatic serial binding and replay verified. Follow up when the provider publishes a new eligible reading.
7. **First release** — [0.1.0 published](release.md) and deployed. Native checks and image scans passed on AMD64 and ARM64.
   - **7.1 Operational verification** — completed. A real manual reading matched SQLite, REST, retained MQTT, HA sensors and hourly statistics. Correction and deletion verified in isolation.
   - **7.2 Documentation and public examples** — completed. See [operations](operations.md) and [manual entry](manual-entry.md).
   - **7.3 Legacy HA inventory** — completed. Legacy manual input, its template sensor, tariff helper, old cost entity, import integration and development statistics were identified. The legacy template was disabled and the unselected development series cleared. The optional importer was confirmed inactive after restarting Home Assistant. Original usage and cost statistics were retained. See [retirement and rollback](operations.md#legacy-home-assistant-resources).
8. **Diagnostics** — completed. [0.2.0](diagnostics.md). Isolated checks and [native CI](https://github.com/renatoccosta/water-meter-tracker/actions/runs/52859043498) passed on ARM64 and AMD64.
   - **8.1–8.3** SQLite checkpoints, worker results and authenticated API.
   - **8.4–8.6** MQTT Discovery, 08:00 daily local polling, manual trigger, dashboard and HA alerts.
   - **8.7** Synthetic upgrade, failure, API and isolated HA/MQTT verification.
   - **8.8** [0.2.0 published](release.md) and deployed. Migration and data preservation verified. HA loaded all 21 diagnostic entities and both alert automations. A manual poll through HA completed successfully. The owner visually verified the dashboard. The owner confirmed the first scheduled 08:00 poll succeeded.
9. **Tariffs and costs** — complete. Production migration and Energy costs approved.
   - **9.1** [Billing evidence and open questions](billing.md). [Source priority accepted](decisions/0014-billing.md); provider fields and legacy HA pricing inspected.
   - **9.2** [Billing persistence](data-model.md#billing) complete in development.
   - **9.3** [Marginal estimates](billing.md) complete in development.
   - **9.4** [Cycle reconciliation](billing.md#cycle-reconciliation-94) complete in development.
   - **9.5** [Hidroluz individual charges](hidroluz.md) complete in development.
   - **9.6** [REST-first financial management](decisions/0015-interface-api.md) complete in development:
     - **9.6.1** [Financial REST API](billing-api.md) complete in development; tested independently of HA.
     - **9.6.2** [Financial MQTT Discovery](integrations.md#financial-mqtt-sensors) complete in development; no automatic cost statistics.
     - **9.6.3** [Costs tab](billing-api.md#home-assistant-costs-tab) complete in development.
     - **9.6.4** [Invoicing tab](billing-api.md#home-assistant-invoicing-tab) complete in development. Provider autofill requires explicit confirmation.
     - **9.6.5** [Tariffs tab](billing-api.md#home-assistant-tariffs-tab) complete in development. Two-tier HA editor, variable tiers in REST.
     - **9.6.6** [Financial alerts](billing-api.md#financial-alerts) complete in development. Pending invoice reminders off by default.
     - **9.6.7** [Integrated verification](development.md#stage-96-financial-integration-lab) passed with disposable HA, MQTT and Chromium at 390 and 1280 px.
   - **9.7** External cost statistics.
     - **9.7.1** [Attribution policy](decisions/0016-cost-statistics.md) accepted; [acceptance plan](cost-statistics.md) documented.
     - **9.7.2** Exact interval allocation and largest-remainder rounding complete in development.
     - **9.7.3** Sparse UTC cost hours and local calendar totals complete in development.
     - **9.7.4** Local cost persistence and revision checkpoints complete in development.
     - **9.7.5** Opt-in WebSocket cost delivery implemented in development; simulated Recorder tested.
     - **9.7.6** Cost diagnostics and partial-write recovery tested in development.
     - **9.7.7** [Isolated Energy validation](cost-statistics.md#977--isolated-energy-results) passed on Core 2026.12.3; no production cutover.
   - **9.8** Historical reconciliation (offline rehearsal complete).
     - **9.8.1** [Offline evidence inventory and discrepancy report](billing-history.md) implemented.
     - **9.8.2** [Explicit offline review](billing-history.md#explicit-offline-decisions-982) implemented; exceptions reviewed.
     - **9.8.3** [Isolated rehearsal](billing-history.md#983--copy-only-rehearsal) passed for both calendars.
   - **9.9** Historical projection, release and controlled Energy cutover.
     - **9.9.1** [Historical cost hours](billing-history.md#991--historical-hours) rebuilt and verified offline.
     - **9.9.2** [Residual handoff](billing-history.md#992--residual-handoff) verified offline; water history unchanged.
     - **9.9.3** [Combined Energy validation](cost-statistics.md#993--combined-energy-validation) passed in disposable Home Assistant.
     - **9.9.4** [0.3.0 release](release.md): upgrade, restore, security checks and multiarch publication.
     - **9.9.5** Production migrated to 0.3.0 after backup and restore rehearsal. Billing history, tariff estimate and MQTT verified. Home Assistant restarted; five dashboard views, REST sensors and billing automations verified. Owner confirmed the dashboard before cost activation.
     - **9.9.6** [Production Energy costs](cost-statistics.md#996--production-cutover) enabled and verified via WebSocket; owner confirmed Water totals in the Energy dashboard.

Backup scheduling and retention belong to independent infrastructure, not the application.
