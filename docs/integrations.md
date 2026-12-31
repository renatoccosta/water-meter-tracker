# Home Assistant outputs

Stage 3 publishes one unit/channel per application instance. Both outputs are disabled by default. Use a single application process per SQLite file and a dedicated statistic ID and MQTT prefix per stream. Do not point a development instance at production.

## Configuration

See [.env.example](../.env.example). The table lists application variables. For development Compose substitute WMT_DEV_ for WMT_ in every name. Production Compose uses WMT_ directly. No ports need to be opened for outbound clients.

| Variable | Meaning |
| --- | --- |
| WMT_UNIT, WMT_CHANNEL | Existing unit key and channel (default main) |
| WMT_SYNC_SECONDS | Poll interval after success, 5–86400 seconds, default 60 |
| WMT_HA_ENABLED | Enable hourly external water statistics |
| WMT_HA_URL | Full WebSocket URL ending in /api/websocket, preferably wss |
| WMT_HA_TOKEN | Administrator access token for the dedicated target |
| WMT_WATER_STATISTIC_ID | Dedicated water_meter_tracker identifier, e.g. water_meter_tracker:dev_water |
| WMT_MQTT_ENABLED | Enable current readings and discovery |
| WMT_MQTT_HOST, WMT_MQTT_PORT | Broker hostname and TCP port |
| WMT_MQTT_TLS | Enable TLS with system CA verification, set broker port separately |
| WMT_MQTT_USERNAME, WMT_MQTT_PASSWORD | Optional broker credentials |
| WMT_MQTT_PREFIX | Dedicated topic root ending in a slash |
| WMT_DISCOVERY_PREFIX | Discovery root, default homeassistant |

Use encrypted transports outside an isolated lab. Environment values can be visible to Docker administrators. Keep configuration private and avoid printing resolved Compose output. A token has broad privileges. The client rejects redirects. No authentication data is required for disabled outputs.

## MQTT

The publisher uses retained QoS 1 messages. Under the configured prefix, state carries the physical value in m³, effective UTC timestamp, source and optional adapter. Missing readings produce null fields. Discovery advertises three sensors with distinct identifiers derived from the prefix. None has a state_class. Availability uses online, an offline last will and a graceful offline publication. The worker republishes after reconnect and each polling interval. Disablement or a prefix change does not remove old retained topics.

## Statistics

The service reconstructs UTC hours from SQLite and compares state and sum to recorder/statistics_during_period in batches of up to 168 points. It imports differences through recorder/import_statistics and verifies each modified batch by reading it back. Remote values never drive consumption calculations. A missed acknowledgement or restart triggers a fresh comparison. The MQTT worker operates independently. Each output retries failures with exponential delays capped at 60 seconds. Check warning logs for the affected worker and exception type. GET /health remains a process liveness check.

See [ADR 0009](decisions/0009-delivery.md) before changing destinations. No cost calculation or publication is included.

## Isolated verification

Run `docker build --target checks .` for the standard suite including the loopback WebSocket server. Run `sh scripts/statistics/outputs.sh` for a separate Docker smoke test. The latter shares a fresh network-disabled HA namespace with a disposable Mosquitto and the runtime image. It uses synthetic observations and a temporary token from the Stage 1 lab, no published ports or host service credentials. Images and build cache remain local. The test verifies Recorder readback and broker payloads. It does not pair the HA MQTT integration or inspect dashboard rendering.

## Private MQTT credentials

Use [the template](../examples/mqtt/credentials.example.json) for a local `private/mqtt.json` with nonempty username and password fields. Protect the parent directory (0700), restrict the file to its owner and grant read access to the container UID 10001. Check permissions again after edits. The file contains plaintext. Never commit it or put a password in the template.

Add `-f compose.mqtt.yaml` after the base Compose file. The overlay mounts only the file read-only at /run/secrets/mqtt.json and clears the legacy username/password environment variables. WMT_MQTT_SECRET_PATH selects the host file. Use separate files for separate environments. For direct runs set WMT_MQTT_CREDENTIALS_FILE. When a file is selected, a missing or invalid file prevents authentication, even if legacy credentials are present. The client reads the file again at each connection. Recreate the application container after replacing a bind-mounted file.

The overlay does not enable MQTT automatically. Validate with `docker compose -f compose.dev.yaml -f compose.mqtt.yaml config -q`. Choose an address reachable from inside the application container and configure TLS for untrusted networks.

## Private Home Assistant token

Copy the [empty template](../examples/home-assistant/credentials.example.json) to `private/home_assistant.json` and fill the token locally. Restrict the directory to the owner and grant read access to the file to container UID 10001. The file is plaintext. Use `-f compose.home-assistant.yaml` after the base Compose file. WMT_HA_SECRET_PATH overrides the host path. The overlay clears WMT_HA_TOKEN and mounts the JSON read-only. Direct runs may use WMT_HA_CREDENTIALS_FILE. A selected file takes precedence without fallback to an environment token.

For a host-networked HA, the overlay adds host.docker.internal as a host gateway alias. Use the full WebSocket URL. Mounting the file alone does not enable publication. Keep WMT_HA_ENABLED (development WMT_DEV_HA_ENABLED) false during read-only checks. Enabling the worker authorizes writes to the configured statistic. Use separate tokens per environment.

## Financial MQTT sensors (development, 9.6.2)

When MQTT is enabled the same worker publishes a retained QoS 1 JSON snapshot
to `<WMT_MQTT_PREFIX>billing` on each sync. Discovery uses the existing device,
availability and prefix-derived IDs. No sensor declares a state class. These
values are for display and automation, not Energy statistics or a ledger.
Restrict broker read access: retained balances are sensitive even without
document references. Do not share a prefix between streams.

| Keys | Meaning |
|---|---|
| cycle_volume, cycle_estimate | Current cycle m³ and BRL through known readings |
| marginal_rate, tier, tier_remaining | BRL/m³, one-based marginal tier and remaining m³ |
| provider_cost, invoice_cost | Latest unambiguous individual amount per source in closed cycles, BRL |
| selected_cost, cost_source | Last closed cycle only, BRL and estimate/provider/invoice |
| pending_invoices, billing_discrepancies, billing_conflicts | Counts of closed cycles awaiting invoices, differing invoice/provider amounts and ambiguous evidence |
| tariff_status | active or missing as of the configured local date |

Decimal quantities are strings, absent values JSON null, and zero is explicit.
Latest invoice and provider amounts may refer to different cycles; never subtract
these sensors. Use the [REST API](billing-api.md) for same-cycle comparisons,
source references and missing-estimate reasons.
