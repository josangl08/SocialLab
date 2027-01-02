"""Puerta de CI por contenido: ¿pasó el CI con lo que hay en las rutas de cada workflow?

Uso: python3 .github/scripts/ci_verde.py [--commit REF] [workflow.yml ...]
Códigos: 0 todos verdes, 1 alguno no, 2 no se pudo consultar o mal uso.
"""

from __future__ import annotations

import argparse
import http.client
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

WORKFLOWS = ["backend-ci.yml", "frontend-ci.yml", "e2e.yml"]
SIN_CONCLUSION = ("cancelled", "skipped")


def git(raiz: Path | None, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=raiz, capture_output=True, text=True, check=True
    ).stdout.strip()


def rutas_push(texto: str) -> list[str]:
    """Lista `on.push.paths`. Ante algo que no entiende falla: leer a medias daría un falso verde."""
    rutas: list[str] = []
    claves: list[tuple[int, str]] = []  # (sangría, clave) desde la raíz hasta la línea actual
    for linea in texto.splitlines():
        cuerpo = linea.strip()
        if not cuerpo or cuerpo.startswith("#"):
            continue
        sangria = len(linea) - len(linea.lstrip())
        dentro = [c for _, c in claves] == ["on", "push", "paths"]
        if dentro and cuerpo.startswith("- ") and sangria >= claves[-1][0]:
            item = re.fullmatch(r"""- +(?:"([^"]+)"|'([^']+)'|([^"'#\s]+))(?:\s+#.*)?""", cuerpo)
            if not item:
                raise ValueError(f"ruta ilegible en on.push.paths: {cuerpo}")
            rutas.append(next(g for g in item.groups() if g))
            continue
        if dentro and sangria > claves[-1][0]:
            raise ValueError(f"línea inesperada en on.push.paths: {cuerpo}")
        while claves and claves[-1][0] >= sangria:
            claves.pop()
        clave = re.match(r"""["']?([\w-]+)["']?:(?:\s|$)""", cuerpo)
        if clave:
            claves.append((sangria, clave.group(1)))
    if not rutas:
        raise ValueError("no se encuentra on.push.paths")
    return rutas


def ejecuciones(repo: str, workflow: str) -> list[dict[str, Any]]:
    url = (
        f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs"
        "?event=push&per_page=100"
    )
    peticion = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(peticion, timeout=15) as respuesta:
        datos = json.loads(respuesta.read())
    lista = datos.get("workflow_runs") if isinstance(datos, dict) else None
    if not isinstance(lista, list):
        raise ValueError("respuesta sin workflow_runs")
    return lista


def mismo_contenido(raiz: Path, sha: str, ref: str, rutas: list[str]) -> bool:
    # Un SHA que no está en el clon hace fallar a git y se descarta.
    pathspecs = [f":(glob){r}" for r in rutas]
    orden = ["git", "diff", "--quiet", sha, ref, "--", *pathspecs]
    return subprocess.run(orden, cwd=raiz, capture_output=True).returncode == 0


def comprobar(raiz: Path, repo: str, ref: str, workflow: str) -> tuple[bool, str]:
    rutas = rutas_push(git(raiz, "show", f"{ref}:.github/workflows/{workflow}"))
    iguales = [
        e for e in ejecuciones(repo, workflow) if mismo_contenido(raiz, e["head_sha"], ref, rutas)
    ]
    iguales.sort(key=lambda e: e["run_started_at"], reverse=True)

    def linea(estado: str, e: dict[str, Any]) -> str:
        return f"{workflow}: {estado} {e['head_sha'][:7]} {e['head_branch']}"

    for e in iguales:
        if e["status"] == "completed" and e["conclusion"] not in SIN_CONCLUSION:
            verde = e["conclusion"] == "success"
            return verde, linea("verde" if verde else "rojo", e)
    for e in iguales:
        if e["status"] != "completed":
            return False, linea("en curso", e)
    if iguales:
        return False, linea("cancelado u omitido", iguales[0])
    return False, f"{workflow}: sin ejecución"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", default="HEAD", metavar="REF")
    parser.add_argument("workflows", nargs="*", default=WORKFLOWS)
    args = parser.parse_args()

    try:
        # Desde la raíz: los pathspecs `:(glob)` son relativos al directorio actual.
        raiz = Path(git(None, "rev-parse", "--show-toplevel"))
        ref = git(raiz, "rev-parse", "--verify", f"{args.commit}^{{commit}}")
        remoto = git(raiz, "remote", "get-url", "origin")
        repo = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", remoto)
        if not repo:
            raise ValueError("el remoto origin no es de GitHub")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"no se pudo consultar: {exc}")
        return 2

    codigo = 0
    for workflow in args.workflows:
        try:
            verde, texto = comprobar(raiz, repo.group(1), ref, workflow)
        except (
            OSError,  # incluye HTTPError, URLError y el tiempo agotado
            http.client.HTTPException,
            ValueError,
            KeyError,
            TypeError,
            subprocess.CalledProcessError,
        ) as exc:
            print(f"{workflow}: no se pudo consultar ({exc})")
            codigo = 2
            continue
        print(texto)
        if not verde:
            codigo = max(codigo, 1)
    return codigo


if __name__ == "__main__":
    sys.exit(main())
