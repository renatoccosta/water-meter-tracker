#!/bin/sh
# Test the actual image entrypoint with fresh storage and no external network.
set -eu
image=${1:-$(docker build -q .)}
cid=$(docker run --rm -d --network none --cap-drop ALL \
    --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=32m,mode=1777 \
    --tmpfs /data:rw,uid=10001,gid=10001,mode=0700 \
    --security-opt no-new-privileges:true "$image")
trap 'docker stop -t 20 "$cid" >/dev/null' EXIT
docker exec -i "$cid" python - <<'PY'
import json
import os
import sqlite3
import time
from urllib.error import HTTPError
from urllib.request import urlopen

assert os.getuid() == 10001
assert os.statvfs("/").f_flag & os.ST_RDONLY
base = "http://127.0.0.1:8000"
for attempt in range(30):
    try:
        with urlopen(base + "/health", timeout=2) as response:
            assert response.status == 200 and json.load(response) == {"status": "ok"}
        break
    except OSError:
        if attempt == 29:
            raise
        time.sleep(1)
with sqlite3.connect("file:/data/water.sqlite3?mode=ro", uri=True) as db:
    assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0008_archive_costs",)
    # The SQLite security review assumes no FTS5 indexes exist.
    assert not db.execute(
        "SELECT 1 FROM sqlite_schema WHERE type='table' AND lower(sql) LIKE '%fts5%'"
    ).fetchone(), "Reassess SQLite FTS5 vulnerabilities before adding full-text search"
for endpoint in ("meters", "billing/summary"):
    try:
        urlopen(base + "/api/v1/" + endpoint, timeout=2)
    except HTTPError as exc:
        assert exc.code == 503 and json.load(exc)["detail"] == "api_disabled"
    else:
        raise AssertionError("API enabled without credentials")
print(os.uname().machine, "runtime checks passed")
PY
