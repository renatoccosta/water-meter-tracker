FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim@sha256:531f855bda2c73cd6ef67d56b733b357cea384185b3022bd09f05e002cd144ca AS uv
FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f AS base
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
# Runtime uses the locked virtual environment, not package installers.
RUN rm -rf /usr/local/lib/python3.13/site-packages/pip /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
    /usr/local/lib/python3.13/ensurepip /usr/local/bin/pip*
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
