#!/bin/sh
set -eu
image=${1:-$(docker build -q .)}
work=$(mktemp -d)
trap 'rm -- "$work/runtime.tar" "$work/report.json"; rmdir "$work"' EXIT
docker save --platform "linux/$(docker image inspect --format '{{.Architecture}}' "$image")" \
    -o "$work/runtime.tar" "$image"
chmod 644 "$work/runtime.tar"
docker run --rm --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true \
    -v "$work/runtime.tar:/runtime.tar:ro" \
    aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 \
    image --cache-dir /tmp/cache --no-progress --scanners vuln --input /runtime.tar \
    --format json > "$work/report.json"
python3 scripts/review-scan.py "$work/report.json"
