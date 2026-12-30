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

Use the [package](../examples/home-assistant/water_meter.yaml) and the
[dashboard card](../examples/home-assistant/dashboard.yaml) from the same revision.
This is a **single-meter** form. Helpers are shared by all users, not private browser
fields. Limit access to trusted operators and avoid concurrent edits. Hiding a
dashboard is not access control.

1. Check the installation ID with `GET /api/v1/meters?unit=demo` (replace demo).
   In **all five** package URLs replace port 18081, host and meter ID 1 as needed.
   Production Compose defaults to 8080. Loopback works from HA using host networking
   on the Docker host, not from an independent bridge container. Use a protected
   route in that case. Never expose an unencrypted token over an untrusted network.
2. Copy the two YAML examples into a private `wmt/` directory under HA configuration.
   Set `wmt_authorization: "Bearer <application-token>"` in HA's secrets.yaml, not in
   the card. This is the Tracker API token, **not** the HA WebSocket token.
3. For MQTT users, replace the three sensor IDs with the actual Discovery entity IDs.
   If MQTT is disabled, remove the first entities card. REST works independently.
4. For a sidebar dashboard, create `wmt/panel.yaml`:

```yaml
views:
  - title: Water
    path: readings
    cards:
      - !include dashboard.yaml
```

Merge these keys into HA's configuration.yaml without duplicating existing sections:

```yaml
homeassistant:
  packages:
    water_meter: !include wmt/water_meter.yaml

lovelace:
  dashboards:
    water-meter:
      mode: yaml
      title: Water meter
      icon: mdi:water
      show_in_sidebar: true
      filename: wmt/panel.yaml
```

Alternatively, omit the Lovelace section and paste dashboard.yaml as a manual card
in an existing dashboard. Validate configuration before loading. Schedule a restart
if REST commands are not yet loaded. Verify the five `rest_command.wmt_*` actions,
three scripts and three helpers. The optional poll action requires [0.2.0 diagnostics](diagnostics.md). Try **List IDs** first; an empty list is normal
when there are only historical or provider readings.

### Using the form

- Enter the physical register in m³, not usage. Use a point or comma and up to
  six fractional digits. **Now** sets the time without saving. For a backdated
  entry, select the actual date and time in HA's local timezone instead.
- **Register** asks for confirmation. Read the persistent notification for the
  revision ID and outcome. Check existing readings after a timeout before retrying.
- **List IDs** shows the ten most recent active manual readings by measurement
  time. For older entries use the current observations endpoint, not a superseded ID.
- **Correct** uses the selected ID and both replacement fields. **Delete** uses
  only the ID. Confirm the action and refresh IDs before another edit. Neither
  operation is available for provider or historical readings.
- A backdated entry can change hourly totals without changing the latest MQTT
  reading. Allow time for asynchronous delivery before checking Energy.

## Verification

Run `docker build --target checks .` and `sh scripts/statistics/manual.sh`.
The latter requires isolated bridge gateway support. It creates a disposable
network, HA instance and API with synthetic credentials and temporary SQLite.
It checks the loaded card configuration, current time, listing, registration,
local-to-UTC conversion, correction, replay and deletion. It does not render a
browser or test live MQTT sensors. The lab removes its own containers and network.
