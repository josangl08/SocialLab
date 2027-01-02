"""Tests desde spec.md y design.md (D1–D2) para pytest en paralelo con xdist.

Cubren:
- openspec/changes/flujo-agil/specs/cierre-reutilizable/spec.md
  (Requirement: Tests del backend en paralelo)
- openspec/changes/flujo-agil/design.md (D1 y D2)

No consultan la base de datos real, no lanzan `-m integration` ni llaman a GitHub.
"""

from __future__ import annotations

import configparser
import importlib.util
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
from types import ModuleType
from typing import Any

import pytest
import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
CIERRE_PATH = REPO_ROOT / ".github" / "scripts" / "cierre.py"
BACKEND_CI_PATH = REPO_ROOT / ".github" / "workflows" / "backend-ci.yml"
PYTEST_INI_PATH = BACKEND_DIR / "pytest.ini"
REQUIREMENTS_DEV_PATH = BACKEND_DIR / "requirements-dev.txt"
OVERDUE_TEST_REL = "tests/test_overdue_ad13.py"


def _load_cierre_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("cierre_paralelo_under_test", CIERRE_PATH)
    assert spec is not None and spec.loader is not None, f"No se pudo cargar {CIERRE_PATH}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _has_xdist_auto(tokens: list[str]) -> bool:
    """Devuelve True si la orden pasa `-n auto` (o `-n=auto` / `-nauto`)."""
    for idx, token in enumerate(tokens):
        if token in ("-n=auto", "-nauto"):
            return True
        if token == "-n" and idx + 1 < len(tokens) and tokens[idx + 1] == "auto":
            return True
    return False


def _has_marker_not_integration(tokens: list[str]) -> bool:
    for idx, token in enumerate(tokens):
        if token == "-m" and idx + 1 < len(tokens) and tokens[idx + 1] == "not integration":
            return True
        if token == "-m=not integration":
            return True
    return False


def _extract_junitxml_path(tokens: list[str]) -> Path:
    for idx, token in enumerate(tokens):
        if token.startswith("--junitxml="):
            return Path(token.split("=", 1)[1])
        if token == "--junitxml" and idx + 1 < len(tokens):
            return Path(tokens[idx + 1])
    raise AssertionError(f"La orden de pytest no incluye --junitxml: {tokens!r}")


def _collect_node_ids(test_rel_path: str) -> list[str]:
    env = {**os.environ, "DATABASE_URL": ""}
    env.pop("TEST_DATABASE_URL", None)
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            test_rel_path,
            "--collect-only",
            "-o",
            "addopts=",
            "-q",
            "-m",
            "not integration",
            "--no-cov",
        ],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, (
        f"Falló la recogida de {test_rel_path} (rc={proc.returncode}):\n"
        f"{proc.stdout}\n{proc.stderr}"
    )
    node_ids = [line.strip() for line in proc.stdout.splitlines() if "::" in line]
    assert node_ids, f"No se recogieron tests en {test_rel_path}:\n{proc.stdout}"
    return node_ids


@pytest.mark.parametrize("completo", [False, True], ids=["rapido", "completo"])
def test_cierre_pytest_usa_n_auto_en_rapido_y_completo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, completo: bool
) -> None:
    """D1 + spec: cierre.py lanza pytest con `-n auto` en modo rápido y en --completo,
    manteniendo `-m "not integration"` y la cobertura exigida cuando `completo=True`."""
    cierre = _load_cierre_module()
    captured: dict[str, Any] = {}

    def fake_lanzar(
        orden: list[str], cwd: Path, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        captured["orden"] = list(orden)
        captured["cwd"] = cwd
        captured["env"] = dict(env) if env is not None else {}
        xml_path = _extract_junitxml_path(orden)
        xml_path.write_text(
            '<testsuites><testsuite tests="10" failures="0" errors="0" skipped="0" /></testsuites>',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(orden, 0, stdout="10 passed in 0.50s\n", stderr="")

    monkeypatch.setattr(cierre, "lanzar", fake_lanzar)

    ok, _salida, pasan, omitidos = cierre.pytest(REPO_ROOT, tmp_path, completo)

    orden: list[str] = captured["orden"]
    assert ok is True
    assert pasan == 10
    assert omitidos == 0
    assert _has_xdist_auto(orden), f"cierre.py debe pasar `-n auto` a pytest; recibió {orden!r}"
    assert "tests/" in orden
    assert _has_marker_not_integration(orden), (
        f'cierre.py debe mantener `-m "not integration"`; recibió {orden!r}'
    )
    assert captured["env"].get("DATABASE_URL") == ""
    assert "TEST_DATABASE_URL" not in captured["env"]
    if completo:
        assert "--cov=." in orden
        assert "--cov-fail-under=80" in orden
        assert "--no-cov" not in orden
    else:
        assert "--no-cov" in orden


def test_cierre_pytest_cuenta_pasados_y_omitidos_igual_en_paralelo(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Scenario (spec.md): Mismo recuento que en serie — pasados y omitidos exactos."""
    cierre = _load_cierre_module()
    captured_orden: list[str] = []

    def fake_lanzar(
        orden: list[str], cwd: Path, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        captured_orden.extend(orden)
        xml_path = _extract_junitxml_path(orden)
        xml_path.write_text(
            '<testsuites><testsuite tests="7" failures="0" errors="0" skipped="3" /></testsuites>',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(
            orden, 0, stdout="4 passed, 3 skipped in 0.42s\n", stderr=""
        )

    monkeypatch.setattr(cierre, "lanzar", fake_lanzar)

    ok, _salida, pasan, omitidos = cierre.pytest(REPO_ROOT, tmp_path, False)

    assert _has_xdist_auto(captured_orden), (
        f"El cierre debe ejecutarse con `-n auto`; recibió {captured_orden!r}"
    )
    assert ok is True
    assert pasan == 4
    assert omitidos == 3


def test_cierre_pytest_fallo_en_worker_paralelo_marca_rojo_y_muestra_salida(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Scenario (spec.md): Un test falla en paralelo — cuenta como fallo y conserva la salida."""
    cierre = _load_cierre_module()
    captured_orden: list[str] = []
    worker_output = (
        "[gw0] [ 50%] PASSED tests/test_ok.py::test_ok\n"
        "[gw1] [100%] FAILED tests/test_fallo.py::test_roto\n"
        "AssertionError: fallo en worker paralelo\n"
    )

    def fake_lanzar(
        orden: list[str], cwd: Path, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        captured_orden.extend(orden)
        xml_path = _extract_junitxml_path(orden)
        xml_path.write_text(
            '<testsuites><testsuite tests="2" failures="1" errors="0" skipped="0" /></testsuites>',
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(orden, 1, stdout=worker_output, stderr="")

    monkeypatch.setattr(cierre, "lanzar", fake_lanzar)

    ok, salida, pasan, omitidos = cierre.pytest(REPO_ROOT, tmp_path, False)

    assert _has_xdist_auto(captured_orden), (
        f"El cierre debe ejecutarse con `-n auto`; recibió {captured_orden!r}"
    )
    assert ok is False
    assert pasan == 1
    assert omitidos == 0
    assert "FAILED tests/test_fallo.py::test_roto" in salida
    assert "fallo en worker paralelo" in salida


def test_backend_ci_usa_n_auto_y_mantiene_cobertura_y_not_integration() -> None:
    """D1 + spec: backend-ci.yml ejecuta pytest con `-n auto` sin cambiar filtro ni cobertura."""
    workflow = yaml.safe_load(BACKEND_CI_PATH.read_text(encoding="utf-8"))
    assert isinstance(workflow, dict)
    steps = workflow["jobs"]["test"]["steps"]
    pytest_steps = [step for step in steps if step.get("name") == "Run pytest with coverage"]
    assert len(pytest_steps) == 1, (
        "backend-ci.yml debe tener exactamente un paso 'Run pytest with coverage'"
    )

    run_cmd = pytest_steps[0]["run"]
    assert isinstance(run_cmd, str)
    tokens = shlex.split(run_cmd)

    assert tokens[0] == "pytest"
    assert _has_xdist_auto(tokens), (
        f"El paso 'Run pytest with coverage' debe incluir `-n auto`; tiene: {run_cmd!r}"
    )
    assert "tests/" in tokens
    assert _has_marker_not_integration(tokens), (
        f'backend-ci.yml debe mantener `-m "not integration"`; tiene: {run_cmd!r}'
    )
    assert "--cov=." in tokens
    assert "--cov-fail-under=80" in tokens


def test_pytest_ini_no_activa_paralelismo_para_fichero_suelto_ni_integracion() -> None:
    """Scenarios (spec.md) + D1: fichero suelto e integración van en serie (sin `-n` en addopts)."""
    parser = configparser.ConfigParser()
    parser.read(PYTEST_INI_PATH, encoding="utf-8")
    assert parser.has_section("pytest")

    raw_addopts = parser.get("pytest", "addopts", fallback="")
    non_comment_lines = [
        line.strip()
        for line in raw_addopts.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    tokens = shlex.split(" ".join(non_comment_lines))

    forbidden = [
        tok
        for tok in tokens
        if tok == "-n"
        or tok.startswith("-n=")
        or (tok.startswith("-n") and len(tok) > 2)
        or tok == "--numprocesses"
        or tok.startswith("--numprocesses=")
        or tok == "--dist"
        or tok.startswith("--dist=")
    ]
    assert not forbidden, (
        f"backend/pytest.ini no debe activar xdist en addopts; encontrado: {forbidden!r}"
    )
    assert _has_marker_not_integration(tokens), (
        f'backend/pytest.ini debe mantener `-m "not integration"` en addopts; tiene: {tokens!r}'
    )


def test_requirements_dev_fija_pytest_xdist_3_9_0() -> None:
    """D1: `pytest-xdist==3.9.0` fijado en backend/requirements-dev.txt."""
    lines = [
        line.split("#", 1)[0].strip()
        for line in REQUIREMENTS_DEV_PATH.read_text(encoding="utf-8").splitlines()
    ]
    xdist_lines = [
        line for line in lines if line and line.lower().startswith(("pytest-xdist", "pytest_xdist"))
    ]
    assert len(xdist_lines) == 1, (
        f"backend/requirements-dev.txt debe fijar pytest-xdist una vez; encontrado: {xdist_lines!r}"
    )
    assert xdist_lines[0] == "pytest-xdist==3.9.0", (
        f"Se esperaba 'pytest-xdist==3.9.0' en requirements-dev.txt; encontrado: {xdist_lines[0]!r}"
    )


def test_overdue_ad13_ids_estables_entre_dos_recogidas() -> None:
    """D2: dos recogidas separadas en el tiempo de test_overdue_ad13.py producen los mismos ids."""
    primera = _collect_node_ids(OVERDUE_TEST_REL)
    time.sleep(0.05)
    segunda = _collect_node_ids(OVERDUE_TEST_REL)

    assert primera == segunda, (
        "Los ids recogidos de test_overdue_ad13.py cambian entre ejecuciones (rompe xdist):\n"
        f"Solo en 1.ª: {sorted(set(primera) - set(segunda))}\n"
        f"Solo en 2.ª: {sorted(set(segunda) - set(primera))}"
    )

    prefix = (
        f"{OVERDUE_TEST_REL}::test_startup_resolves_running_job_to_publish_uncertain_before_restore"
    )
    assert f"{prefix}[pasado]" in primera
    assert f"{prefix}[futuro]" in primera
