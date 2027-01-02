#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

git fetch origin
# Todo el despliegue usa este SHA: un push a mitad no cuela un commit sin comprobar.
OBJETIVO="$(git rev-parse origin/main)"

if ! python3 .github/scripts/ci_verde.py --commit "${OBJETIVO}" backend-ci.yml; then
  echo "Error: sin CI verde confirmado. No se ha cambiado nada (ver §13 de docs/despliegue/produccion.md)" >&2
  exit 1
fi

git checkout main
git merge --ff-only "${OBJETIVO}"
# Con main local por delante, el merge no hace nada y sale con 0.
if [ "$(git rev-parse HEAD)" != "${OBJETIVO}" ]; then
  echo "Error: main local tiene commits que no están en origin/main" >&2
  exit 1
fi

docker compose build

# Después de compilar, para no gastar el margen de 10 min en la compilación.
# Asignación simple: si `ps` falla, `set -e` detiene el script en vez de darlo por parado.
servicios="$(docker compose ps --status running --services)"
if printf '%s\n' "${servicios}" | grep -qx backend; then
  if ! docker compose exec -T backend python - < deploy/publicaciones_proximas.py; then
    echo "Error: hay publicaciones próximas o no se han podido comprobar. El backend no se ha reiniciado" >&2
    exit 1
  fi
else
  echo "Aviso: el backend no está en marcha; no se comprueban las publicaciones próximas"
fi

docker compose up -d

fallo() {
  echo "Error: $1" >&2
  docker compose logs --tail 50 backend
  echo "El contenedor nuevo sigue en marcha: ver §13 de docs/despliegue/produccion.md" >&2
  exit 1
}

# 36 intentos x 5 s = 180 s: cada cron job tarda unos 3 s en registrarse.
for _ in $(seq 1 36); do
  # Sin -f: el cuerpo distingue el estado. Las comillas evitan que "not_running" cuente.
  estado="$(curl -sS --max-time 5 http://127.0.0.1:8000/health/scheduler 2>/dev/null || true)"
  case "${estado}" in
    *'"running"'*)
      docker image prune -f
      echo "Despliegue correcto: el planificador está en marcha"
      exit 0
      ;;
    *'"disabled"'*)
      fallo "planificador desactivado: revisa SCHEDULER_ENABLED en backend/.env.production"
      ;;
  esac
  sleep 5
done

fallo "el planificador no funciona tras 180 s"
