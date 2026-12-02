#!/usr/bin/env bash
set -euo pipefail

# Optional explicit database migration before app boot (never seeds demo data).
if [ "${RUN_MIGRATIONS_ON_STARTUP:-false}" = "true" ]; then
  echo "[MineGuard Nexus] Running Alembic database migrations..."
  alembic -c alembic.ini upgrade head
fi

# Optional SHA-256 verified ONNX model provisioning for ephemeral cloud disks (e.g., Render).
if [ -n "${AI_MODEL_URL:-}" ]; then
  echo "[MineGuard Nexus] Verifying/provisioning AI model weights from AI_MODEL_URL..."
  python -m app.ai.provision || echo "[MineGuard Nexus] Continuing startup without AI weights; check AI_MODEL_URL/AI_MODEL_SHA256."
fi

PORT="${PORT:-8000}"
WORKERS="${WEB_CONCURRENCY:-1}"
FORWARDED_ALLOW_IPS="${TRUSTED_PROXY_IPS:-127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16}"

echo "[MineGuard Nexus] Starting FastAPI server on 0.0.0.0:${PORT} (workers=${WORKERS})..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --workers "${WORKERS}" \
  --proxy-headers \
  --forwarded-allow-ips="${FORWARDED_ALLOW_IPS}"
