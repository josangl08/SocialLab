#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

git fetch
git checkout main
git pull --ff-only

docker compose up -d --build
docker image prune -f

for _ in $(seq 1 30); do
  if curl -fsS --max-time 5 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "Despliegue correcto: /health responde 200"
    exit 0
  fi
  sleep 2
done

echo "Error: /health no respondió 200 tras 60 s" >&2
docker compose logs --tail 50
exit 1
