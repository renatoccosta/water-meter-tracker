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
