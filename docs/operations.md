# Running Water Meter Tracker

Use one writer per SQLite file. The database, not Home Assistant (HA), owns the
readings. The procedure below uses Docker Compose on the Docker host. Do not run
these commands in an existing deployment unless you intend to change it.

## First installation

1. Use a private deployment directory outside the source checkout. Copy the
   [production Compose file](../compose.yaml) and only the overlays you need.
   Never merge the development file. Check listeners with `ss -ltn` and reserve a
   loopback port. Keep the Compose project name stable: it determines the data volume.
2. Create a private .env (mode 0600). Example for a **new** deployment:

```sh
umask 077
test ! -e .env && (
  set -C
  cat > .env <<'ENV'
WMT_IMAGE=ghcr.io/renatoccosta/water-meter-tracker:0.1.0
WMT_PORT=8080
WMT_UNIT=demo
WMT_CHANNEL=main
WMT_TIMEZONE=America/Sao_Paulo
WMT_HA_ENABLED=false
WMT_MQTT_ENABLED=false
WMT_HIDROLUZ_ENABLED=false
ENV
  python3 -c 'import secrets; print("WMT_API_TOKEN=" + secrets.token_urlsafe(48))' >> .env
)
```

For immutable deployments replace the tag with the [verified digest](release.md).
Use your own unit, timezone and channel. Keep settings out of shell history and
avoid logging expanded Compose configuration. Check for shell variables overriding
.env. The baseline Compose file does not set automatic restart or log rotation;
choose these in your deployment configuration, e.g. `restart: unless-stopped`
and Docker log size/count limits.

3. For a **fresh** database, run:

```sh
docker compose config -q
docker compose pull app
docker compose up -d --wait app
docker compose ps
curl -fsS http://127.0.0.1:8080/health
```

Adjust the port in examples if changed. Expect HTTP 200 and `{"status":"ok"}`.
Startup applies migrations in /data. For a migration or restore, prepare a
separate volume first; do not initialize an empty replacement over existing data.
4. Register the installation using the [manual API](manual-entry.md) with the
   same unit and channel, or verify the restored installation ID. Follow the
   [history procedure](history.md) before enabling outputs if importing prior usage.
5. Enable [Hidroluz](hidroluz.md), [MQTT and HA](integrations.md) independently
   as needed. Mount only required credential files, readable by UID 10001.
   Keep the complete chosen file list on **every** Compose invocation. For example,
   after configuring MQTT and HA credentials and endpoints:

```sh
docker compose -f compose.yaml -f compose.mqtt.yaml -f compose.home-assistant.yaml config -q
docker compose -f compose.yaml -f compose.mqtt.yaml -f compose.home-assistant.yaml up -d --wait app
```

Include `-f compose.hidroluz.yaml` when using the provider overlay. Recreate with
`up` after changing settings; a restart alone does not reload the environment.
6. Install the [HA form](manual-entry.md#home-assistant-example). Complete the
   [Energy cutover checklist](history.md#energy-cutover-checklist) separately.
   On the tested HA version an external statistic cannot use an entity or fixed
   unit price without a separate cost statistic. Record previous preferences
   privately; switching to consumption only means losing automatic cost updates.
   Never purge the old series or count overlapping sources.

## Routine checks

| Signal | What to check |
| --- | --- |
| HTTP | Health is liveness only. A 503 from management means the API token is unset. |
| Readings | Compare the latest active revision, source and effective time with the meter. Inspect audit history before retrying a write. |
| MQTT | Check retained availability and state and the three HA entities. A discovery prefix change can leave old entities behind. |
| Statistics | Compare hourly state and cumulative sum with SQLite-derived totals. Check Energy period changes, not the physical register. |
| Provider | Review logs for rejected polls, conflicts or retries. A successful login or unchanged register does not prove a new period was imported. |

Inspect limited logs locally with `docker compose logs --since 1h app`. Redact
private values before sharing. Check disk space, snapshot age and restore results.
Periodic backup scheduling is external to Tracker; installing it does not start
a backup job. Protect credentials separately from ordinary database archives.

## Upgrade and rollback

1. Read release notes and the [security review](security.md). Record the active
   image digest, Compose files, environment, volume name and HA preferences.
   Check administrative access to the previous image and secrets before proceeding.
2. Pause incoming edits and provider ingestion for the final recovery point.
   Use a consistent SQLite online backup or a cleanly stopped database, not a
   live file copy. Keep snapshots private and off the application volume.
3. Restore into **new isolated storage**. Verify the checksum, SQLite
   `PRAGMA integrity_check` (ok), `PRAGMA foreign_key_check` (no rows), migration
   version, meter IDs, latest revisions, archive boundary and totals.
   Test the target image on a disposable copy with networking disabled, no live
   credentials, integrations off and /data writable by UID/GID 10001. Startup
   can change the schema. Never point a test container at the live volume.
4. In a maintenance window, disable outputs, change WMT_IMAGE to the reviewed
   digest, validate Compose, pull and run `up -d --wait app` with all overlays.
   Confirm database identity, health and authenticated reads before re-enabling
   each worker. Verify MQTT, statistics and provider logs. Avoid simultaneous writers.
5. If verification fails, stop the affected writer, preserve the failed volume
   and any post-snapshot readings, and restore the previous configuration and
   image with a **separate compatible database copy**. Do not assume down-migrations.
   Reconcile later readings before resuming sync. Restore the old Energy selection
   if needed and verify external hours already published after the snapshot:
   restoring SQLite alone does not undo remote changes. Never use `down -v`.

## Legacy Home Assistant resources

After a cutover, inventory Energy preferences, entity and statistics registries,
template inputs, automations, scripts and dashboard cards. Search for explicit
references as well as related entities: template dependencies may not appear in
the related-items view. Check external consumers separately.

- Keep the active MQTT sensors, manual-entry helpers, scripts, REST commands
  and production statistic. Confirm only one source covers each usage period.
- Treat a legacy manual input and its derived template sensor as a pair. If
  approved, disable the template first and retain the input for rollback.
  Do not purge either historical usage or cost statistics.
- An old generated cost entity may become unavailable after removing pricing.
  Keep tariff settings until the pricing migration is decided. Switching
  consumption sources does not transfer costs.
- A stopped development instance does not remove its statistics. Leaving an
  unselected series in place does not add it to Energy. Check other uses of
  any third-party import integration before disabling it; Tracker uses native
  WebSocket imports.
- Before changes, preserve settings and IDs. After each change check the
  dashboard, MQTT availability and Energy selection. To roll back, restore
  dependencies first, then the dependent sensor and previous pricing preferences.
