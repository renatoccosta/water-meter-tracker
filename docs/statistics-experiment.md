# Stage 1 external statistics experiment

## Reproduction

From the repository root run `sh scripts/statistics/run.sh` on a Docker host. The initial image downloads and browser build require network access and several GB of disk. This optional experiment is separate from application dependencies and CI. It takes no target URL, password or existing HA installation.

The runner starts a digest-pinned Home Assistant Core 2026.12.3 container with no external network, published ports or persistent configuration. A lab-only component issues short-lived credentials for an administrator and a regular user. The onboarding wizard uses a random password. Do not install the component elsewhere. Chromium shares the isolated network namespace and receives the temporary access token over stdin. The runner stops its own disposable instance on exit. Images and build cache remain local. Discovery can log multicast errors with networking disabled.

## Protocol observed on ARM64

Follow the [WebSocket handshake](https://developers.home-assistant.io/docs/api/websocket/) at /api/websocket. Invalid authentication returned auth_invalid. A regular user authenticated but received unauthorized on import. An administrator succeeded. Missing metadata returned invalid_format. The lab uses the built-in Recorder and Energy integrations.

Example request matching the tested schema in Core's components/recorder/websocket_api.py:

```json
{
  "id": 1,
  "type": "recorder/import_statistics",
  "metadata": {
    "statistic_id": "water_meter_tracker:dev_water",
    "source": "water_meter_tracker",
    "name": "Lab Water",
    "mean_type": 0,
    "has_sum": true,
    "unit_class": "volume",
    "unit_of_measurement": "m³"
  },
  "stats": [{"start": "2024-01-01T00:00:00-03:00", "state": 74, "sum": 0}]
}
```

Cost uses water_meter_tracker:dev_water_cost, unit_class null, BRL and cumulative amounts. Both series have independent sums. Use aware timestamps on the hour. A naive timestamp and 03:30Z were rejected with home_assistant_error. Read back via recorder/statistics_during_period after acknowledgement. The probe checks row count, boundaries, state, sum and change.

## Results on 2026-12-28

For January 1, 2024 in America/Sao_Paulo, local midnight mapped to 03:00 UTC. The day spanned 24 hours. The first import left a gap at 01:00 and assigned the entire 3 m³ change to 02:00. Inserting 76 at 01:00 yielded changes of 2 and 1. Replacing that hour with 75 and replaying produced these same three rows twice.

| Local hour | Physical m³ | Sum m³ | Change m³ | Cost sum BRL | Cost change BRL |
| --- | ---: | ---: | ---: | ---: | ---: |
| 00:00 | 74 | 0 | 0 | 0 | 0 |
| 01:00 | 75 | 1 | 1 | 4 | 4 |
| 02:00 | 77 | 3 | 2 | 12 | 8 |

Daily changes were 3 m³ and BRL 12. energy/save_prefs and energy/get_prefs round-tripped a water source with stat_energy_from and stat_cost. Playwright 1.55.0 opened the Energy water editor in frontend 20261125.7 and confirmed the selected options Lab Water and Lab Cost (BRL) in their respective lists.

This verifies selector compatibility and Recorder totals. Chart rendering, long-term retention, deletion of stale points, fractional rounding, time zone transitions, outages and other HA versions remain untested. Costs are synthetic inputs. No tariff calculation or production synchronization was implemented.
