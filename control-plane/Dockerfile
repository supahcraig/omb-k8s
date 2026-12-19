# ─── Stage 1: Build React frontend ────────────────────────────────────────────
FROM node:20-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci --prefer-offline
COPY frontend/ ./
RUN npm run build

# ─── Stage 2: Runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime
WORKDIR /app

# Python dependencies installed before copying app source for layer caching.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Application source
COPY config.py database.py main.py models.py schemas.py ./
COPY routers/ ./routers/
COPY services/ ./services/

# React SPA served by FastAPI at /app/static/
COPY --from=frontend-builder /frontend/build ./static

# Bundled workload and driver YAMLs — seeded into SQLite on first startup
COPY workloads/ /app/workloads/
COPY drivers/   /app/drivers/

ENV OMB_DB_PATH=/data/omb_ui.db \
    OMB_NAMESPACE=default \
    PORT=8000

EXPOSE 8000

# What this image is, for the UI and GET /api/meta. Last, so a new commit rebuilds
# only this layer. Set by the publish workflow and `make image`; a plain
# `docker build` says "dev". Never set at deploy time: it must describe the image.
ARG OMB_BUILD_VERSION=dev
ARG OMB_BUILD_COMMIT=
ARG OMB_BUILD_TIME=
LABEL org.opencontainers.image.version="${OMB_BUILD_VERSION}" \
      org.opencontainers.image.revision="${OMB_BUILD_COMMIT}" \
      org.opencontainers.image.created="${OMB_BUILD_TIME}"
ENV OMB_BUILD_VERSION="${OMB_BUILD_VERSION}" \
    OMB_BUILD_COMMIT="${OMB_BUILD_COMMIT}" \
    OMB_BUILD_TIME="${OMB_BUILD_TIME}"

CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
