"""Lectura completa de consultas PostgREST, que corta cada respuesta en 1000 filas."""

from typing import Any, Callable

PAGE_SIZE = 1000


def fetch_all(build_query: Callable[[], Any]) -> list[dict[str, Any]]:
    """Todas las filas de la consulta. `build_query` crea una consulta nueva por página y debe
    fijar un orden total (desempate por `id`) para no repetir ni saltar filas."""
    rows: list[dict[str, Any]] = []
    while True:
        page = build_query().range(len(rows), len(rows) + PAGE_SIZE - 1).execute().data or []
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
