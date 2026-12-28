FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca AS uv
FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS base
FROM base AS dependencies
COPY --from=uv /usr/local/bin/uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-cache && mkdir /data && chown 10001:10001 /data
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1

FROM dependencies AS checks
RUN uv sync --locked --no-cache && chown 10001:10001 /app
COPY src src
COPY tests tests
ENV HOME=/tmp
USER 10001:10001
RUN ruff format --check . && ruff check . && pyright && pytest -q

FROM base
WORKDIR /app
COPY --from=dependencies /app/.venv /app/.venv
COPY --from=dependencies --chown=10001:10001 /data /data
COPY src src
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 WMT_DATABASE_PATH=/data/water.sqlite3
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=4s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "water_meter_tracker.main:app", "--app-dir", "src", "--host", "0.0.0.0", "--port", "8000"]
