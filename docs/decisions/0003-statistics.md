# ADR-0003 — External statistics for Energy

**Accepted for the tested HA version, 2026-12-28**

## Context

Late readings can change past hourly consumption. The Energy dashboard must reflect corrections without creating a second consumption series through MQTT.

## Decision

Use the native WebSocket command `recorder/import_statistics` for hourly external statistics. Keep SQLite authoritative. Use `water_meter_tracker:water` for consumption and optionally `water_meter_tracker:water_cost` for a separately computed cumulative cost. The Import Statistics custom integration is unnecessary for the tested path.

## Evidence

On ARM64, Core 2026.12.3 and frontend 20261125.7 accepted historical inserts, corrections and replay. An intermediate correction changed hourly deltas from 2 and 1 to 1 and 2 m³. The daily total stayed at 3 m³. Both water and BRL cost appeared as selected options in Chromium. See the [reproduction and results](../statistics-experiment.md).

## Consequences

Import requires administrator privileges. Production credential handling and deployment require separate approval. Verify writes by reading back the affected range. Recompute all affected cumulative points before retrying. Overwriting a timestamp does not establish how to remove obsolete points. Validate deletion, fractional precision and cross-version behavior before migrating real history. Keep external cost statistics optional until billing rules are defined.
