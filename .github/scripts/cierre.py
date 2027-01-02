"""Cierre de un cambio: ejecuta las comprobaciones y reutiliza lo que sigue valiendo.

Uso: python3 .github/scripts/cierre.py [--completo] [--estado] [--cambio <nombre>]
Códigos: 0 verde, 1 algo rojo o pendiente, 2 mal uso, fuera de git u otro cierre en marcha.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RUFF_BASE = "BLE001,B904,S110,F401,F841"
COBERTURA = ["--cov=.", "--cov-report=term", "--cov-fail-under=80"]
LINEAS_DE_ERROR = 30

ENTRADAS: dict[str, list[str]] = {
    "estatico": ["backend", ".github/scripts", ".github/ci-baseline.json"],
    "pytest": [
        "backend",
        "deploy",
        "docker-compose.yml",
        "frontend/src",
        "docs/diseno/baseline-colores.json",
        ".github/scripts",
        ".github/ci-baseline.json",
        ".github/workflows",
    ],
    "eslint": ["frontend", ".github/scripts", ".github/ci-baseline.json"],
    "vitest": ["frontend"],
    "build": ["frontend"],
    "tipos-e2e": ["frontend"],
}
CON_TESTS = ("pytest", "vitest")

Resultado = tuple[bool, str, "int | None", "int | None"]  # verde, salida, pasan, omitidos


class Rojo(Exception):
    """Una orden de la suite falló; el mensaje es lo que se muestra."""


def decir(texto: str) -> None:
    print(texto, flush=True)


def git(raiz: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=raiz,
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    ).stdout


def lanzar(
    orden: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            orden,
            cwd=cwd,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise Rojo(f"{orden[0]}: no se pudo ejecutar ({error.strerror})") from error


def exigir(orden: list[str], cwd: Path, env: dict[str, str] | None = None) -> str:
    proceso = lanzar(orden, cwd, env)
    salida = proceso.stdout + proceso.stderr
    if proceso.returncode != 0:
        raise Rojo(salida or f"{orden[0]}: código {proceso.returncode}")
    return salida


def linea_base(raiz: Path, clave: str, informe: Path, salida_herramienta: str) -> None:
    script = raiz / ".github" / "scripts" / "ci_baseline.py"
    proceso = lanzar([sys.executable, str(script), clave, str(informe)], raiz)
    if proceso.returncode != 0:
        raise Rojo(f"{salida_herramienta}\n{proceso.stdout}{proceso.stderr}")


# --- suites -----------------------------------------------------------------


def estatico(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    cwd = raiz / "backend"
    exigir(["ruff", "format", "--check", "."], cwd)
    exigir(["ruff", "check", ".", "--extend-ignore", RUFF_BASE], cwd)
    informe = tmp / "ruff.json"
    ruff = lanzar(
        [
            "ruff",
            "check",
            ".",
            "--select",
            RUFF_BASE,
            "--output-format",
            "json",
            "-o",
            str(informe),
        ],
        cwd,
    )
    linea_base(raiz, "ruff", informe, ruff.stdout + ruff.stderr)
    mypy = lanzar(["mypy", "."], cwd)
    informe = tmp / "mypy.txt"
    informe.write_text(mypy.stdout, encoding="utf-8")
    linea_base(raiz, "mypy", informe, mypy.stdout + mypy.stderr)
    return True, "", None, None


def pytest(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    informe = tmp / "pytest.xml"
    # Sin base de datos, también en ramas cuyo conftest.py no la vacía.
    env = {**os.environ, "DATABASE_URL": ""}
    env.pop("TEST_DATABASE_URL", None)
    orden = [
        "pytest",
        "tests/",
        "-n",
        "auto",
        "-m",
        "not integration",
        "-q",
        f"--junitxml={informe}",
    ]
    proceso = lanzar(orden + (COBERTURA if completo else ["--no-cov"]), raiz / "backend", env)
    salida = proceso.stdout + proceso.stderr
    try:
        suites = list(ET.parse(informe).getroot().iter("testsuite"))
        total, fallos, errores, omitidos = (
            sum(int(s.get(campo, "")) for s in suites)
            for campo in ("tests", "failures", "errors", "skipped")
        )
    except (OSError, ET.ParseError, ValueError):
        return False, f"{salida}\npytest: informe ilegible", None, None
    pasan = total - fallos - errores - omitidos
    return proceso.returncode == 0 and pasan > 0, salida, pasan, omitidos


def eslint(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    informe = tmp / "eslint.json"
    proceso = lanzar(["npx", "eslint", ".", "-f", "json", "-o", str(informe)], raiz / "frontend")
    linea_base(raiz, "eslint", informe, proceso.stdout + proceso.stderr)
    return True, "", None, None


def vitest(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    informe = tmp / "vitest.json"
    orden = ["npx", "vitest", "--run", "--reporter=default", "--reporter=json"]
    orden.append(f"--outputFile.json={informe}")
    if completo:
        orden.append("--coverage")
    proceso = lanzar(orden, raiz / "frontend")
    salida = proceso.stdout + proceso.stderr
    try:
        datos = json.loads(informe.read_text(encoding="utf-8"))
        omitidos = int(datos["numPendingTests"]) + int(datos["numTodoTests"])
        pasan = int(datos["numTotalTests"]) - int(datos["numFailedTests"]) - omitidos
    except (OSError, ValueError, KeyError, TypeError):
        return False, f"{salida}\nvitest: informe ilegible", None, None
    return proceso.returncode == 0 and pasan > 0, salida, pasan, omitidos


def build(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    exigir(["npm", "run", "build"], raiz / "frontend")
    return True, "", None, None


def tipos_e2e(raiz: Path, tmp: Path, completo: bool) -> Resultado:
    exigir(["npx", "tsc", "-p", "tsconfig.e2e.json"], raiz / "frontend")
    return True, "", None, None


SUITES = {
    "estatico": estatico,
    "pytest": pytest,
    "eslint": eslint,
    "vitest": vitest,
    "build": build,
    "tipos-e2e": tipos_e2e,
}


def aplica(raiz: Path, suite: str) -> bool:
    return suite != "tipos-e2e" or (raiz / "frontend" / "tsconfig.e2e.json").exists()


# --- huella y registro ------------------------------------------------------


def sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def estado_fichero(ruta: Path) -> str:
    if ruta.is_symlink():
        return f"enlace {os.readlink(ruta)}"
    if ruta.is_file():
        return f"{int(os.access(ruta, os.X_OK))} {sha256(ruta)}"
    return "carpeta"


def entorno() -> list[str]:
    partes = [platform.platform(), platform.python_version()]
    ejecutable = shutil.which("pytest")
    if ejecutable:
        raiz_entorno = Path(ejecutable).parent.parent
        paquetes = raiz_entorno.glob("lib/python*/site-packages/*.dist-info")
        partes += sorted(p.name for p in paquetes) or ["ausente"]
    else:
        partes.append("ausente")
    try:
        partes.append(exigir(["node", "--version"], Path.cwd()).strip())
    except Rojo:
        partes.append("ausente")
    return partes


def huella(raiz: Path, suite: str) -> str:
    listado = git(raiz, "ls-files", "-co", "--exclude-standard", "-z", "--", *ENTRADAS[suite])
    # Lo borrado se omite: git lo lista hasta el commit y la huella debe ser la misma después.
    rutas = sorted(ruta for ruta in set(listado.split("\0")) - {""} if os.path.lexists(raiz / ruta))
    partes = [[ruta, estado_fichero(raiz / ruta)] for ruta in rutas]
    # .env: git los ignora y cambian resultados. Su hash solo vive dentro de la huella final.
    for carpeta in ("backend", "frontend"):
        for fichero in sorted((raiz / carpeta).glob(".env*")):
            partes.append([f"{carpeta}/{fichero.name}", estado_fichero(fichero)])
    lock_node = raiz / "frontend" / "node_modules" / ".package-lock.json"
    partes.append(["node_modules", sha256(lock_node) if lock_node.is_file() else "ausente"])
    partes.append(["entorno", *entorno()])
    partes.append(["cierre.py", sha256(Path(__file__))])
    return hashlib.sha256(json.dumps(partes).encode()).hexdigest()


def leer_registro(fichero: Path, suite: str) -> dict[str, Any] | None:
    try:
        datos = json.loads(fichero.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    campos = {"huella", "nivel", "pasan", "omitidos", "fecha"}
    if not isinstance(datos, dict) or not campos <= datos.keys():
        return None
    if suite in CON_TESTS and not all(isinstance(datos[c], int) for c in ("pasan", "omitidos")):
        return None
    return datos


def vigente(registro: dict[str, Any] | None, suite: str, actual: str, completo: bool) -> bool:
    if registro is None or registro["huella"] != actual:
        return False
    return not completo or suite not in CON_TESTS or registro["nivel"] == "completo"


def guardar(fichero: Path, datos: dict[str, Any]) -> None:
    temporal = fichero.with_suffix(".tmp")
    try:
        temporal.write_text(json.dumps(datos), encoding="utf-8")
        os.replace(temporal, fichero)
    except OSError:
        decir(f"{fichero.stem}: no se pudo guardar; no se podrá reutilizar")


def borrar_verde(fichero: Path, suite: str, actual: str) -> None:
    registro = leer_registro(fichero, suite)
    if registro is None or registro["huella"] != actual:
        return
    try:
        fichero.unlink()
    except OSError:
        decir(f"{suite}: no se pudo borrar el verde guardado; no te fíes de --estado")


# --- candado ----------------------------------------------------------------


def comprobar_candado(raiz: Path, cambio: str | None) -> bool:
    if cambio is None:
        decir("candado: no aplica")
        return True
    lock = raiz / "openspec" / "changes" / cambio / "tests.lock"
    lineas = lock.read_text(encoding="utf-8", errors="replace").split("\n") if lock.exists() else []
    rutas, fallos = 0, []
    for numero, linea in enumerate(lineas, 1):
        campos = linea.split("#", 1)[0].split()
        if not campos:
            continue
        rutas += 1
        if len(campos) == 1:
            fallos.append(f"SIN HASH {campos[0]}")
        elif len(campos) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", campos[1]):
            fallos.append(f"LÍNEA DAÑADA {numero}")
        elif not (raiz / campos[0]).is_file():
            fallos.append(f"FALTA {campos[0]}")
        elif sha256(raiz / campos[0]) != campos[1].lower():
            fallos.append(f"CAMBIADO {campos[0]}")
    for fallo in fallos:
        decir(f"candado: {fallo}")
    if not rutas:
        decir("candado: sin tests bloqueados")
    elif not fallos:
        decir(f"candado: {rutas} intactos")
    return not fallos


# --- modos ------------------------------------------------------------------


def resumen(completo: bool, recuentos: dict[str, tuple[int, int]]) -> str:
    pasan = " · ".join(f"{suite} {recuentos[suite][0]}" for suite in CON_TESTS)
    omitidos = sum(recuentos[suite][1] for suite in CON_TESTS)
    nivel = "completo" if completo else "rápido"
    return f"cierre {nivel}: {pasan} · omitidos {omitidos} · integración no lanzada"


def consultar(raiz: Path, registros: Path, completo: bool, candado_ok: bool) -> int:
    faltan = [] if candado_ok else ["candado roto"]
    if git(raiz, "status", "--porcelain").strip():
        faltan.append("hay cambios sin commitear")
    recuentos: dict[str, tuple[int, int]] = {}
    for suite in SUITES:
        if not aplica(raiz, suite):
            decir(f"{suite}: no aplica")
            continue
        registro = leer_registro(registros / f"{suite}.json", suite)
        if registro is None or not vigente(registro, suite, huella(raiz, suite), completo):
            faltan.append(f"{suite}: sin resultado verde vigente")
        elif suite in CON_TESTS:
            recuentos[suite] = (registro["pasan"], registro["omitidos"])
    if faltan:
        for falta in faltan:
            decir(f"falta: {falta}")
        return 1
    arbol = git(raiz, "rev-parse", "--short", "HEAD^{tree}").strip()
    decir(f"{resumen(completo, recuentos)} · árbol {arbol}")
    return 0


def cerrar(raiz: Path, registros: Path, completo: bool, tmp: Path) -> int:
    nivel = "completo" if completo else "rapido"
    recuentos: dict[str, tuple[int, int]] = {}
    verde_total = True
    for suite, ejecutar in SUITES.items():
        if not aplica(raiz, suite):
            decir(f"{suite}: no aplica")
            continue
        fichero = registros / f"{suite}.json"
        antes = huella(raiz, suite)
        registro = leer_registro(fichero, suite)
        if registro is not None and vigente(registro, suite, antes, completo):
            detalle = ""
            if suite in CON_TESTS:
                recuentos[suite] = (registro["pasan"], registro["omitidos"])
                detalle = f" · {registro['pasan']} pasan · {registro['omitidos']} omitidos"
            decir(f"{suite}: reutilizado{detalle}")
            continue

        inicio = time.monotonic()
        try:
            verde, salida, pasan, omitidos = ejecutar(raiz, tmp, completo)
        except Rojo as error:
            verde, salida, pasan, omitidos = False, str(error), None, None
        segundos = round(time.monotonic() - inicio)

        cambiado = huella(raiz, suite) != antes
        if not verde:
            verde_total = False
            decir(f"{suite}: ROJO")
            decir("\n".join(salida.rstrip().splitlines()[-LINEAS_DE_ERROR:]))
            borrar_verde(fichero, suite, antes)
        if cambiado:
            verde_total = False
            decir(f"{suite}: no vale: los ficheros cambiaron durante la ejecución")
        if not verde or cambiado:
            continue

        detalle = ""
        if pasan is not None and omitidos is not None:
            recuentos[suite] = (pasan, omitidos)
            detalle = f" · {pasan} pasan · {omitidos} omitidos"
        decir(f"{suite}: verde{detalle} · {segundos} s")
        fecha = datetime.now(timezone.utc).isoformat(timespec="seconds")
        guardar(
            fichero,
            {
                "huella": antes,
                "nivel": nivel,
                "pasan": pasan,
                "omitidos": omitidos,
                "fecha": fecha,
            },
        )
    if verde_total:
        decir(resumen(completo, recuentos))
    return 0 if verde_total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Cierre reutilizable")
    parser.add_argument("--completo", action="store_true", help="con cobertura")
    parser.add_argument("--estado", action="store_true", help="consulta sin ejecutar")
    parser.add_argument("--cambio", help="cambio cuyo tests.lock se comprueba")
    args = parser.parse_args()

    try:
        raiz = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
    except (OSError, subprocess.CalledProcessError):
        decir("cierre: no es un repositorio git")
        return 2

    cambio = args.cambio
    if cambio is not None:
        if not (raiz / "openspec" / "changes" / cambio).is_dir():
            decir(f"cierre: no existe el cambio {cambio}")
            return 2
    else:
        rama = subprocess.run(
            ["git", "symbolic-ref", "--short", "-q", "HEAD"],
            cwd=raiz,
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        cambio = rama.removeprefix("change/") if rama.startswith("change/") else None

    registros = raiz / git(raiz, "rev-parse", "--git-path", "cierre").strip()
    candado_ok = comprobar_candado(raiz, cambio)
    if args.estado:
        return consultar(raiz, registros, args.completo, candado_ok)
    if not candado_ok:
        return 1

    cerrojo = None  # abierto hasta que el proceso termine: el sistema lo suelta solo
    try:
        registros.mkdir(exist_ok=True)
        cerrojo = (registros / "en-marcha").open("a")
        fcntl.flock(cerrojo, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        decir("cierre: hay otro cierre en marcha")
        return 2
    except OSError:
        decir("cierre: no se pudo guardar el bloqueo ni los resultados")

    with tempfile.TemporaryDirectory() as tmp:
        return cerrar(raiz, registros, args.completo, Path(tmp))


if __name__ == "__main__":
    sys.exit(main())
