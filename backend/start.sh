#!/usr/bin/env bash
set -euo pipefail

# Optional explicit database migration before app boot (never seeds demo data).
if [ "${RUN_MIGRATIONS_ON_STARTUP:-false}" = "true" ]; then
  echo "[MineGuard Nexus] Running Alembic database migrations..."
  alembic -c alembic.ini upgrade head
fi

PORT="${PORT:-8000}"
WORKERS="${WEB_CONCURRENCY:-1}"

echo "[MineGuard Nexus] Starting FastAPI server on 0.0.0.0:${PORT} (workers=${WORKERS})..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT}" \
  --workers "${WORKERS}" \
  --proxy-headers \
  --forwarded-allow-ips='*'
