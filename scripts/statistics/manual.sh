#!/bin/sh
set -eu
cd "$(dirname "$0")"
image=$(docker build -q ../..)
browser=""
if [ "${1:-}" = --browser ]; then browser=$(sh browser-image.sh); fi
lab=""
network=$(docker network create --internal --opt com.docker.network.bridge.gateway_mode_ipv4=isolated "wmt-lab-$$")
api=""
broker=""
cleanup() {
    if [ -n "$api" ]; then docker stop "$api" >/dev/null; fi
    if [ -n "$broker" ]; then docker stop "$broker" >/dev/null; fi
    if [ -n "$lab" ]; then docker stop "$lab" >/dev/null; fi
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
lab=$(sh start.sh manual "$network")
broker=$(docker run --rm -d --network "container:$lab" --user 1883:1883 --cap-drop ALL \
    --entrypoint mosquitto eclipse-mosquitto@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4)
api=$(docker run -d --rm --network "container:$lab" --cap-drop ALL \
    -e WMT_MQTT_ENABLED=true -e WMT_MQTT_HOST=127.0.0.1 -e WMT_SYNC_SECONDS=5 \
    --tmpfs /data:uid=10001,gid=10001 -e WMT_UNIT=lab -e WMT_API_TOKEN=disposable-lab-only "$image" \
    uvicorn water_meter_tracker.main:app --app-dir src --host 127.0.0.1 --port 18081)
docker exec -i "$lab" python - --mqtt < onboard.py
docker exec -i "$lab" python - < manual.py
docker exec -i "$lab" python - initial < financial_flow.py
docker exec -i -e PYTHONPATH=/app/src "$api" python - <<'PY'
from datetime import date
from pathlib import Path
from water_meter_tracker.billing import Charge, CostSource, Cycle
from water_meter_tracker.billing_store import BillingStore
from water_meter_tracker.persistence import open_database
store = BillingStore(open_database(Path("/data/water.sqlite3")), "lab", "main")
key = store.add_cycle(Cycle(date(2024, 2, 1), date(2024, 2, 2)))
store.record(Charge(CostSource.PROVIDER, "fixture", 1, 1234, key))
PY
docker exec -i "$lab" python - provider < financial_flow.py
docker exec -i "$lab" python - < invoices.py
docker exec -i "$lab" python - registered < financial_flow.py
docker exec -i "$lab" python - < tariffs.py
if [ -n "$browser" ]; then
    docker exec "$lab" cat /config/admin | docker run --rm -i \
      --network "container:$lab" --cap-drop ALL --memory 900m --cpus 2 \
      -v "$PWD/financial_browser.py:/browser.py:ro" "$browser" python /browser.py
fi
docker exec -i "$lab" python - < billing_alerts.py
