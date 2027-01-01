# Water Meter Tracker

Self-hosted residential water meter tracking for homes with occasional readings. Combine manual readings, historical imports and optional Hidroluz polling in SQLite. Publish the latest register over MQTT and synchronize consumption history separately with Home Assistant. Physical device adapters are future work.

**[Release 0.3.0](https://github.com/renatoccosta/water-meter-tracker/releases/tag/v0.3.0)** — Linux ARM64 and AMD64. Set `WMT_IMAGE=ghcr.io/renatoccosta/water-meter-tracker:0.3.0`. Read the [upgrade and rollback guide](docs/release.md) before starting the new image.

**New in 0.3.0:** [Billing storage](docs/data-model.md#billing), [financial REST API](docs/billing-api.md), progressive estimates, invoice reconciliation and individual [Hidroluz charges](docs/hidroluz.md). Review broker access: [financial MQTT sensors](docs/integrations.md#financial-mqtt-sensors) are included when MQTT is enabled.

External BRL statistics are **off by default**. Review [cost allocation and checkpoints](docs/cost-statistics.md) and [isolated Energy results](docs/cost-statistics.md#993--combined-energy-validation) before considering a cutover. Upgrading alone does not import legacy invoices or change Energy preferences.

## Operator guides

- [Offline billing review, migration rehearsal and residual cost handoff](docs/billing-history.md)

- [Costs tab](docs/billing-api.md#home-assistant-costs-tab)
- [Invoicing tab](docs/billing-api.md#home-assistant-invoicing-tab)
- [Tariffs tab](docs/billing-api.md#home-assistant-tariffs-tab)
- [Financial alerts](docs/billing-api.md#financial-alerts)

- [Install, monitor, upgrade and recover](docs/operations.md)
- [Register a meter and set up the Home Assistant dashboard](docs/manual-entry.md)
- [Configure outputs](docs/integrations.md) and [switch Energy sources](docs/history.md#energy-cutover-checklist)

## Features

Tracker stores meter installations and versioned readings in SQLite. The [core](docs/data-model.md) rebuilds consumption intervals and hourly totals. Startup applies migrations. The [manual REST API and Home Assistant examples](docs/manual-entry.md) require a dedicated application token. Health checks remain public. [HA outputs](docs/integrations.md) provide optional MQTT Discovery and verified Home Assistant statistics synchronization. Both are disabled by default.

We verified native external statistics in a disposable Home Assistant instance. See the [experiment](docs/statistics-experiment.md) and [ADR 0003](docs/decisions/0003-statistics.md).

Tracker supports [offline historical import and verification](docs/history.md) for physical readings and separate hourly consumption exports. No Energy source changes run automatically.

Tracker supports [Hidroluz polling](docs/hidroluz.md) with automatic association for provisional meters, estimated measurement times and conflict reporting. It is disabled by default.

## Development quick start

With Docker Compose, check that local port 18081 is free and run from the repository root.

```sh
docker compose -f compose.dev.yaml up --build
```

In another terminal run `curl -fsS http://127.0.0.1:18081/health`. Expect HTTP 200 and `{"status":"ok"}`. Ctrl+C stops the foreground development session.

See [development](docs/development.md), [requirements](docs/requirements.md), [architecture](docs/architecture.md), [decisions](docs/decisions/) and [roadmap](docs/roadmap.md).

## License

[MIT](LICENSE)

See the [security policy](SECURITY.md) and [runtime risk review](docs/security.md).
