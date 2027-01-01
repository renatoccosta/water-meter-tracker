#!/bin/sh
set -eu
cd "$(dirname "$0")"
browser=$(sh browser-image.sh)
app=$(docker build -q ../..)
lab=$(sh start.sh)
trap 'docker stop "$lab" >/dev/null' EXIT
trap 'exit 1' INT TERM
docker exec -i "$lab" python - < onboard.py
docker exec "$lab" cat /config/admin | docker run --rm -i --network "container:$lab" \
    --cap-drop ALL -v "$PWD/cost_lab.py:/cost_lab.py:ro" -e PYTHONPATH=/app/src \
    "$app" python -u /cost_lab.py "$@"
docker exec "$lab" cat /config/admin | docker run --rm -i --network "container:$lab" \
    --cap-drop ALL --memory 900m --cpus 2 -v "$PWD/cost_browser.py:/cost_browser.py:ro" \
    "$browser" python -u /cost_browser.py "$@"
