#!/usr/bin/env bash
# Crontab recomendado (cada 5 min):
# */5 * * * * /ruta/al/repo/deploy/watchdog.sh
set -euo pipefail

HEALTH_URL="http://127.0.0.1:8000/health"

if curl -fsS --max-time 10 "$HEALTH_URL" >/dev/null 2>&1; then
  exit 0
fi

sleep 30

if curl -fsS --max-time 10 "$HEALTH_URL" >/dev/null 2>&1; then
  exit 0
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

logger -t sociallab-watchdog "Healthcheck falló dos veces consecutivas; reiniciando backend"
docker compose restart -t 180 backend
