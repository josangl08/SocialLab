"""Publicaciones que un reinicio del backend podría cortar (solo lectura).

Se ejecuta dentro del contenedor en marcha, por la entrada estándar:
    docker compose exec -T backend python - < deploy/publicaciones_proximas.py
Códigos: 0 no hay ninguna, 1 hay alguna. Si la consulta falla, la excepción da código distinto de 0.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

from database.supabase_client import get_supabase_admin_client

MARGEN = timedelta(minutes=10)


def hora(texto: str) -> datetime:
    instante = datetime.fromisoformat(texto)
    return instante if instante.tzinfo else instante.replace(tzinfo=UTC)


def main() -> int:
    # Una sola consulta: con dos, una fila que cambiase de estado entre ambas no saldría.
    filas = (
        get_supabase_admin_client()
        .table("scheduled_jobs")
        .select("post_id, status, scheduled_time")
        .in_("status", ["running", "pending", "retrying", "deferred_quota"])
        .execute()
        .data
    )
    limite = datetime.now(UTC) + MARGEN
    # `running` bloquea siempre: «Publicar ahora» no cambia la hora futura de un post programado.
    proximas = [f for f in filas if f["status"] == "running" or hora(f["scheduled_time"]) <= limite]
    for f in proximas:
        print(f"post_id={f['post_id']} estado={f['status']} hora={f['scheduled_time']}")
    return 1 if proximas else 0


if __name__ == "__main__":
    sys.exit(main())
