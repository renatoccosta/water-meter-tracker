# Diagnostics and on-demand polling (0.2.0)

These features are not in the published 0.1.0 image. Run one process for each
SQLite file. Back up and test a restore before upgrading. Migration
`0005_diagnostics` adds a table without changing readings. Use a compatible
snapshot for rollback; 0.1.0 does not know this revision.

## Configuration

Set the selected unit and channel, even for a diagnostics-only installation.
Example for a production deployment (use the WMT_DEV_ prefix in development):

```dotenv
WMT_TIMEZONE=America/Sao_Paulo
WMT_HIDROLUZ_SCHEDULE=08:00
WMT_READING_STALE_DAYS=35
```

Update custom Compose files as well as .env: replace WMT_HIDROLUZ_INTERVAL_SECONDS
with the two new variables above. The old interval is no longer used. Configure
[provider access](hidroluz.md) separately. The default timezone is UTC. The
schedule is strict 24-hour HH:MM in the configured IANA zone. At startup the
worker waits for the next future slot, not an immediate login or catch-up.
Repeated wall times run on the first occurrence; nonexistent times roll forward
by the DST gap. Provider date-only observations retain their original São Paulo
interpretation. The clock is rechecked at least once a minute while waiting.

Transport failures and HTTP 5xx schedule retries after 15, 30, 60 then 360 minutes
until success or the next daily slot, whichever comes first. No fast retries for
credential, parsing or other HTTP errors. A manual request replaces a pending
retry but never moves the daily time. Requests during a running poll are rejected;
a daily slot crossed by a running poll is covered by that poll. Retry timers and
queued requests do not survive a restart. Review the latest result after restarting.

## Authenticated API

Use the [management bearer token](manual-entry.md), never an HA token.

| Request | Meaning |
| --- | --- |
| GET /health | Public process liveness only; unchanged by integration failures |
| GET /api/v1/diagnostics | Application version/start, overall status, reading age, checkpoint health and integration results |
| POST /api/v1/hidroluz/poll | No body; 202 accepted asynchronously, 409 hidroluz_disabled or poll_in_progress |

A 202 is not a successful import. Check the next last_attempt and last_success.
Unknown readings have null age and stale flag. Staleness starts at 35 elapsed
24-hour days by default (configurable), based on the newest effective observation
across sources, not receipt or login time. A successful empty import does not
reset the age. Keep the physical serial private; it is already available via the
authenticated meters endpoint, not in retained diagnostics.

### Interpreting results

- DISABLED: not configured to run. PENDING: waiting for the first result or no
  statistics available. RUNNING: current operation; a retry keeps ERROR visible
  until recovery. OK: successful check. WARNING: review conflicts, a newer
  unmatched serial, missing/stale readings, reported flow or checkpoint failure.
  ERROR takes priority over WARNING. Use the individual fields for detail.
- Hidroluz: last_attempt, last_success, next_poll, retry_at, last_import (when
  new records were accepted), added and conflicts for the last completed import.
  Counts are not an unresolved-conflict ledger. continuous_flow refers to the
  latest matching portal period, not a live leak detector. An error retains the
  last known successful values. Check status and timestamps before acting.
- Home Assistant: last_success means a nonempty projection was compared with
  Recorder, including readback of any writes. last_verified_hour is the newest
  verified hour, not necessarily a newly written point. A quiet meter can have a
  recent successful sync and an old last_verified_hour.
- MQTT: connected reflects the worker's last observed delivery state. Use the
  REST API and broker availability if retained data stops changing. Errors are
  bounded codes, not raw requests, tokens or portal responses. Results are
  scoped to unit/channel; changing an endpoint does not erase previous attempts.

## Home Assistant

[MQTT Discovery](integrations.md) adds diagnostic sensors on the existing device
and binary sensors for staleness and provider flow. State uses the retained
`<prefix>diagnostics` topic, refreshed on the normal publish cycle. No consumption
state class is added. Treat retained messages as sensitive. Do not use shared
credentials or grant unrelated clients write access to these topics.

Install the updated [manual package](../examples/home-assistant/water_meter.yaml)
and [diagnostics card](../examples/home-assistant/diagnostics.yaml) together.
Add the card to a view, or append this item to the existing views list in
[the sidebar dashboard](manual-entry.md#home-assistant-example):

```yaml
  - title: Diagnostics
    path: diagnostics
    cards:
      - !include diagnostics.yaml
```

Adapt entity IDs to the registry. The button contacts the provider and can
import readings. Only enable it for trusted users. Optionally include
[alerts.yaml](../examples/home-assistant/alerts.yaml) as a separate HA package.
It demonstrates persistent notifications for stale readings, reported flow,
sustained errors and unavailability. HA owns notifications; timed state triggers
reset on HA restart. Do not interpret a missing flow report as a negative report.

## Isolated verification

Run `docker build --target checks .`, `sh scripts/statistics/manual.sh` and
`sh scripts/statistics/outputs.sh`. The labs use synthetic inputs, a disabled
provider button test and temporary HA/Mosquitto instances. They do not validate
live provider credentials or render a browser. See [ADR 0013](decisions/0013-diagnostics.md).

## Cost delivery (development only)

With cost delivery enabled, inspect `integrations.costs` on the authenticated
`GET /api/v1/diagnostics` endpoint or the corresponding `costs_*` MQTT fields.
Discovery exposes status, last success, error code, consecutive failures,
pending hour count, oldest pending hour and latest verified hour. No invoice
amounts or raw exception text are included. Disabled delivery reports DISABLED.

- `pending_hours` counts prepared revisions awaiting verification, not missing
  documents. A blocked rebuild can report ERROR with zero pending hours.
- `last_verified_hour` is the latest currently verified UTC sample, **not** a
  guarantee that earlier revisions are all verified. Check the pending count.
  An idle pass does not advance the last successful remote verification time.
- For `cycle_gap`, review the boundaries between registered cycles. For
  `missing_closure` or `incomplete_estimate`, check the closing reading.
  Resolve competing documents for `ambiguous_charge`. Do not invent readings
  or zero amounts to clear an error. Data errors retry at the sync interval.
- For `authentication_failed`, check credentials and permissions. For
  `statistics_verification_failed` or `sync_failed`, check HA availability.
  Transport retries back off from one to sixty seconds. After a partial write,
  keep the same endpoint, statistic ID and SQLite database: the next attempt
  reads the remote batch and sends only differences. Water runs independently.
