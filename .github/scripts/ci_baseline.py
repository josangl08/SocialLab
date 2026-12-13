"""Compara el número de avisos de una herramienta con su línea base.

Uso: python3 ci_baseline.py <clave> <fichero_de_salida>
Códigos: 0 coincide, 1 el recuento cambia, 2 no se pudo leer.
"""

import json
import re
import sys
from pathlib import Path

BASELINE_PATH = Path(__file__).resolve().parent.parent / "ci-baseline.json"
MYPY_SUMMARY = re.compile(r"Found (\d+) errors? in \d+ files? \(checked \d+ source files?\)")


def count_mypy(output: str) -> int:
    last_line = output.strip().splitlines()[-1]
    if last_line.startswith("Success: no issues found"):
        return 0
    match = MYPY_SUMMARY.fullmatch(last_line)
    if match is None:
        raise ValueError(last_line)
    return int(match.group(1))


def count_ruff(output: str) -> int:
    diagnostics = json.loads(output)
    if not isinstance(diagnostics, list):
        raise ValueError("se esperaba una lista")
    return len(diagnostics)


def count_eslint(output: str) -> int:
    results = json.loads(output)
    if not isinstance(results, list):
        raise ValueError("se esperaba una lista")
    return sum(f["errorCount"] + f["warningCount"] for f in results)


PARSERS = {"mypy": count_mypy, "ruff": count_ruff, "eslint": count_eslint}


def main(key: str, output_file: str) -> int:
    try:
        baseline = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))[key]
        count = PARSERS[key](Path(output_file).read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        print(f"{key}: no se pudo leer la salida")
        return 2
    if count > baseline:
        print(f"{key} sube de {baseline} a {count}")
        return 1
    if count < baseline:
        print(f"{key} baja de {baseline} a {count}: actualiza .github/ci-baseline.json a {count}")
        return 1
    print(f"OK {key}: {count}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("uso: ci_baseline.py <clave> <fichero_de_salida>")
        sys.exit(2)
    sys.exit(main(sys.argv[1], sys.argv[2]))
