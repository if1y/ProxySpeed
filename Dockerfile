# syntax=docker/dockerfile:1

# ---------- frontend build ----------
FROM --platform=$BUILDPLATFORM node:20-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- runtime ----------
FROM python:3.12-slim AS runtime

ARG TARGETOS=linux
ARG TARGETARCH=amd64
ARG XRAY_VERSION=v24.12.31

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    WEB_PASSWORD="" \
    XRAY_BIN=/usr/local/bin/xray

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl unzip \
    && rm -rf /var/lib/apt/lists/*

# Install xray-core
COPY scripts/download-xray.sh /tmp/download-xray.sh
RUN chmod +x /tmp/download-xray.sh \
    && /tmp/download-xray.sh "${XRAY_VERSION}" "${TARGETOS}" "${TARGETARCH}" /usr/local/bin \
    && rm -f /tmp/download-xray.sh

# Backend deps
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

# App code
COPY backend/ /app/backend/
COPY --from=frontend-build /app/frontend/dist /app/frontend/dist

# Non-root user
RUN useradd -m -u 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8080
WORKDIR /app/backend
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
