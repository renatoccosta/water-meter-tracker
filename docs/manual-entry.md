# Manual readings

## Enable the API

Leave the token empty to keep management disabled. The health check remains public. For local development generate a fresh random token and start Compose from the repository root. Keep this shell open. Run the following examples only against a disposable development database with both external outputs disabled.

```sh
export WMT_DEV_API_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose -f compose.dev.yaml up --build -d
base=http://127.0.0.1:18081/api/v1
auth="Authorization: Bearer $WMT_DEV_API_TOKEN"
curl -sS -H "$auth" --json '{"unit":"demo","serial":"example","installed":"2024-01-01T00:00:00-03:00"}' "$base/meters"
```

Set meter to the returned installation ID. Send the physical register in cubic metres as a decimal string to preserve significant zeros. Use an ISO timestamp with T and a UTC offset. Future measurements and timestamps outside the installation are rejected.

```sh
meter=1
url="$base/meters/$meter/readings"
curl -sS -H "$auth" --json '{"measured":"2024-12-27T10:30:00-03:00","volume":"74.224"}' "$url"
curl -sS -H "$auth" "$url"
```

For production Compose or a direct application run, the variable is WMT_API_TOKEN. Keep it separate from WMT_HA_TOKEN. A single token authorizes every unit on the instance. Keep secrets private, rotate by recreating the application with a new value and use HTTPS through a trusted proxy for traffic crossing hosts. Environment variables are visible to Docker administrators.

## Contract

All routes below start with /api/v1 and require the Authorization header.

| Method and path | Result |
| --- | --- |
| POST /meters | Register a unit, serial, installed timestamp and optional channel (default main) |
| GET /meters?unit=demo | List installations for a unit |
| GET /meters/1/readings | Current observations from all sources ordered by measurement time |
| GET /meters/1/readings?history=true | Audit records in revision order, including superseded and deleted versions |
| POST /meters/1/readings | Create a manual observation (201) or return the current revision on replay (200) |
| PUT /meters/1/readings/12 | Replace measured and volume for manual revision 12 |
| DELETE /meters/1/readings/12 | Append a deletion marker for manual revision 12 |

Use the returned revision_id for each subsequent edit. Each result includes prior, meter_id, source, measured, received, volume and deleted. Dates are returned in UTC. Exact replay can return a newer correction or a deletion marker. Check deleted before treating a response as active. Edits never change the meter or origin. Reset flags and provider metadata cannot be submitted here.

401 means missing or incorrect bearer credentials, 404 means an unknown target, 409 indicates a conflict such as decreasing_reading or stale_revision, 422 indicates invalid input and 503 means the token is unset. Refresh the current list after a conflict. Success confirms local persistence. Optional outputs synchronize independently.

## Home Assistant example

1. Review [the package](../examples/home-assistant/water_meter.yaml). Replace the three URLs with an address reachable from HA and the intended meter ID. Loopback in separate containers normally points to different hosts. The supplied URLs work in the shared network namespace of the test lab. Compose binds to host loopback by default.
2. In the intended HA configuration, define `wmt_authorization: "Bearer <application-token>"` in secrets.yaml. Keep the actual token out of this repository.
3. Load the file as a Home Assistant package, for example under `homeassistant.packages.water_meter` with `!include water_meter.yaml`. Merge with existing configuration. Validate before applying any changes.
4. Paste [the card YAML](../examples/home-assistant/dashboard.yaml) into a manual dashboard card. Set the local date and time and enter a reading with a comma or point. Register sends the measurement. Check the persistent notification for the revision ID. For Correct or Delete, enter the current revision ID and confirm. The sample targets one meter. Use the API to browse past revisions.

## Verification

Run `docker build --target checks .` and optionally `sh scripts/statistics/manual.sh`. The latter creates an internal isolated Docker network for HA multicast initialization, runs the actual helpers and script against a temporary SQLite database, then removes its containers and network. It needs Docker support for isolated bridge gateway mode. The dashboard card is an example and is not installed by the script.
