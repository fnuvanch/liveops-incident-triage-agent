# syntax=docker/dockerfile:1.7
# Multi-stage lean Python 3.12 + uv container for LiveOps FastAPI & Streamlit services

FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS builder

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# Install locked production dependencies first for optimal layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source and theme config
COPY src ./src
COPY .streamlit ./.streamlit


FROM python:3.12-slim-bookworm AS runtime

WORKDIR /app

# Create unprivileged user and persistent SQLite data directory
RUN groupadd --system liveops \
    && useradd --system --gid liveops --create-home liveops \
    && mkdir -p /data \
    && chown -R liveops:liveops /app /data

COPY --from=builder --chown=liveops:liveops /app/.venv /app/.venv
COPY --from=builder --chown=liveops:liveops /app/src /app/src
COPY --from=builder --chown=liveops:liveops /app/.streamlit /app/.streamlit
COPY --from=builder --chown=liveops:liveops /app/pyproject.toml /app/pyproject.toml

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LIVEOPS_DB_PATH="/data/liveops.db"

USER liveops

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "src.api:app", "--host", "0.0.0.0", "--port", "8000"]
