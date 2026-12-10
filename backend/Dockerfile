# syntax=docker/dockerfile:1.7
# Build context: repository root (so the evaluation dataset can be bundled).
FROM python:3.12-slim-bookworm AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY --from=ghcr.io/astral-sh/uv:0.5.14 /uv /usr/local/bin/uv
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY backend/ ./

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" PYTHONPATH=/app
RUN groupadd --system --gid 10001 sentinel && useradd --system --uid 10001 --gid sentinel --home /app sentinel \
    && mkdir -p /data/exports /tmp/prom && chown -R sentinel:sentinel /data /tmp/prom
WORKDIR /app
COPY --from=build --chown=sentinel:sentinel /app /app
COPY --chown=sentinel:sentinel evaluation /app/evaluation
USER sentinel
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health/live', timeout=3).status==200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
