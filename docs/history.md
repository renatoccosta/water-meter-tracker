# Offline history migration

Keep the original export and all reports private. Use a dedicated test database with no running output workers. Neither command starts the API or contacts HA. Archive consumption separately from actual meter readings. Do not run both paths on the same observations.

## Hourly consumption export

Use UTF-8 CSV with the header `statistic_id,unit,start,delta`. Each row gives the usage during one hour in m³, including explicit zero hours. Use DD.MM.YYYY HH:MM local hour starts. The importer accepts one ordered series per file. Missing, repeated, ambiguous or nonexistent local hours, future timestamps, negative amounts and incompatible units fail validation. São Paulo is the default timezone. Preserve the original file unchanged.

From a checkout with the locked environment, preview before applying. The example paths are placeholders. Use a private directory accessible only to the current account.

```sh
umask 077
mkdir -p private
export PYTHONPATH=src
uv run --locked python -m water_meter_tracker.consumption private/input.csv
uv run --locked python -m water_meter_tracker.consumption private/input.csv --apply-to private/usage.sqlite3
python3 scripts/history/verify.py private/input.csv private/usage.sqlite3 > private/verification.json
```

For Docker use the runtime image with --network none, PYTHONPATH=/app/src, an input file mounted read-only, and a dedicated writable archive directory. Pass the same python -m command with container paths. Keep the archive separate from any application database with active synchronization.

The importer applies Alembic revisions, appends new hours and checks the complete series before committing. A changed or shortened export fails without replacing accepted data. Replay the complete export for the same statistic ID. The independent verifier expects the original comma-delimited format and checks database integrity, each local timestamp and delta, monthly and annual sums and the grand total. Inspect hours per month for partial coverage. Zero consumption is not evidence that a physical meter was read.

## Physical readings only

Use `python -m water_meter_tracker.history readings.csv --database private/test.sqlite3 --start 2024-01 --end 2024-02` in the same environment. Preview opens the existing migrated database read-only. Register installations first. The CSV header requires meter_id,measured,volume. Optional columns are adapter,external_id,estimated,reset. Use aware ISO datetimes, cumulative m³ strings, and flags 0 or 1. Semicolon delimiters allow decimal commas. Include at most one earlier baseline instant. Use a single unit and channel per batch.

The report covers the full reconciled chain in the selected local months, including existing readings. It flags missing months and absence of a prior baseline. Without a baseline, the first observation contributes zero. Annual totals cover only selected months. Review these bounds before applying. Add `--expected totals.csv --apply` to commit only after matching every independent monthly and yearly total. Supply headers period,consumption with YYYY-MM and YYYY rows in m³. Missing or extra periods also block writes. No reset or missing reading is inferred.

## Verified physical handoff

Work on a copy of the verified archive. Register a fresh installation using Tracker.install. Its start denotes the beginning of tracked service when the actual installation date is unknown. Use the final archived hour and a separately confirmed physical register. Set estimated=True when only the hour is known. Bind once via Tracker.bind_archive(series, anchor), where anchor is a HISTORICAL Reading for this installation. No binding is created automatically. The archive and anchor are protected against further extension or replacement. For corrections across the boundary, rebuild a new staging copy and revalidate.

Tracker.statistics returns historical cumulative sums without a physical state until the handoff. The boundary hour has both the actual register and the archive total. Later consumption increases the sum by physical deltas only. Tracker.points and MQTT remain physical-only. The lab in scripts/statistics/outputs.sh verifies this with synthetic data and WebSocket readback. It does not render the Energy charts or publish the private archive.

## Energy cutover checklist

1. Keep the current Energy source and its Recorder statistics unchanged. Preserve the original export and back up the archive. Confirm the last complete billing interval, timezone and whether the final hour is partial.
2. Compare the offline report against an independently authorized export of the current Energy source for exactly the same period. CSV-to-SQLite equality alone cannot validate the original source.
3. Establish a documented physical baseline at the handoff and account for any gap. Never infer the register from historical usage. Use an explicit archive binding on a staging copy before enabling the statistics worker.
4. In a disposable instance, test a new dedicated statistic ID with the historical cumulative usage and subsequent physical deltas. Verify boundaries, totals, corrections and chart behavior. Never include both overlapping series in the same consumption total.
5. With separate production approval, capture existing Energy preferences and switch only after readback and chart validation. Retain the former statistics. Restore the old selection on discrepancy. No Recorder database edits or purge are required.
