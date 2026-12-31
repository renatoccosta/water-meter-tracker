#!/bin/sh
set -eu
cd "$(dirname "$0")"
image=$(docker build -q ../..)
lab=""
network=$(docker network create --internal --opt com.docker.network.bridge.gateway_mode_ipv4=isolated "wmt-lab-$$")
api=""
cleanup() {
    if [ -n "$api" ]; then docker stop "$api" >/dev/null; fi
    if [ -n "$lab" ]; then docker stop "$lab" >/dev/null; fi
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
lab=$(sh start.sh manual "$network")
api=$(docker run -d --rm --network "container:$lab" --cap-drop ALL \
    --tmpfs /data:uid=10001,gid=10001 -e WMT_UNIT=lab -e WMT_API_TOKEN=disposable-lab-only "$image" \
    uvicorn water_meter_tracker.main:app --app-dir src --host 127.0.0.1 --port 18081)
docker exec -i "$lab" python - < onboard.py
docker exec -i "$lab" python - < manual.py || {
    echo "Manual entry verification failed" >&2
    exit 1
}
