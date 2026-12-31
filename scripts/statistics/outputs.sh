#!/bin/sh
set -eu
cd "$(dirname "$0")"
image=$(docker build -q ../..)
lab=$(sh start.sh)
broker=""
cleanup() {
    if [ -n "$broker" ]; then docker stop "$broker" >/dev/null; fi
    docker stop "$lab" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM
broker=$(docker run --rm -d --network "container:$lab" --user 1883:1883 --cap-drop ALL \
    --entrypoint mosquitto eclipse-mosquitto@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4)
docker exec -i "$lab" python - --mqtt < onboard.py
docker exec "$lab" cat /config/admin | docker run --rm -i --network "container:$lab" \
    --cap-drop ALL -v "$PWD/outputs.py:/outputs.py:ro" -e PYTHONPATH=/app/src \
    "$image" python -u /outputs.py
