#!/bin/sh
set -eu
cd "$(dirname "$0")"
browser=$(sh browser-image.sh)
lab=$(sh start.sh)
trap 'docker stop "$lab" >/dev/null' EXIT
trap 'exit 1' INT TERM
docker exec -i "$lab" python - < onboard.py
docker exec -i "$lab" python - < probe.py
docker exec "$lab" cat /config/admin | docker run --rm -i \
  --network "container:$lab" --cap-drop ALL --memory 900m --cpus 2 \
  -v "$PWD/browser.py:/browser.py:ro" "$browser" python /browser.py
