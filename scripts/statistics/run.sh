#!/bin/sh
set -eu
cd "$(dirname "$0")"
browser=$(docker build -q - <<'BUILD'
FROM mcr.microsoft.com/playwright/python@sha256:640d578aae63cfb632461d1b0aecb01414e4e020864ac3dd45a868dc0eff3078
RUN pip install --no-cache-dir playwright==1.55.0
USER pwuser
BUILD
)
lab=$(sh start.sh)
trap 'docker stop "$lab" >/dev/null' EXIT
trap 'exit 1' INT TERM
docker exec -i "$lab" python - < onboard.py
docker exec -i "$lab" python - < probe.py
docker exec "$lab" cat /config/admin | docker run --rm -i \
  --network "container:$lab" --cap-drop ALL --memory 900m --cpus 2 \
  -v "$PWD/browser.py:/browser.py:ro" "$browser" python /browser.py
