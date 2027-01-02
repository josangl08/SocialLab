"""
Tests de caja negra para `.github/scripts/cierre.py`.

Cubren:
- openspec/changes/cierre-reutilizable/specs/cierre-reutilizable/spec.md
- openspec/changes/cierre-reutilizable/design.md (D3–D6)

Cómo se prueba el script:
- Subproceso sobre el `.github/scripts/cierre.py` real en un repositorio git
  temporal con copia de `.github/scripts/ci_baseline.py`.
- `ruff`, `mypy`, `pytest`, `npx`, `npm` y `node` son ejecutables falsos en un
  `PATH` aislado que solo incluye `git` y esos ejecutables.
- Ningún test lanza `-m integration` ni accede a la base de datos real.
"""

from __future__ import annotations

import atexit
from dataclasses import dataclass
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
CIERRE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "cierre.py"
CI_BASELINE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "ci_baseline.py"
BACKEND_CI_YML = REPO_ROOT / ".github" / "workflows" / "backend-ci.yml"

SUBPROCESS_TIMEOUT = 30
CENTINELA_DB_URL = "postgresql://centinela:centinela@127.0.0.1:1/centinela"
PERMITIDA_DB_URL = "postgresql://pruebas:pruebas@127.0.0.1:1/pruebas"

_FAKE_TOOL_TEMPLATE = """#!{python_exe}
import json
import os
from pathlib import Path
import sys
import time

SELF = Path(sys.argv[0])  # sin resolver: el enlace del test
TOOL = SELF.name
TMP = SELF.parent.parent.parent
CONFIG_PATH = TMP / "fake_config.json"
LOG_PATH = TMP / "fake_calls.jsonl"

cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
argv = sys.argv[1:]

entry = {{
    "tool": TOOL,
    "argv": argv,
    "cwd": os.getcwd(),
    "env": {{
        "DATABASE_URL": os.environ.get("DATABASE_URL"),
        "TEST_DATABASE_URL": os.environ.get("TEST_DATABASE_URL"),
    }},
}}
with LOG_PATH.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry) + "\\n")


def _opt_value(args, flag):
    for i, arg in enumerate(args):
        if arg == flag and i + 1 < len(args):
            return args[i + 1]
        if arg.startswith(flag + "="):
            return arg.split("=", 1)[1]
    return None


if TOOL == "node":
    print(cfg.get("node_version", "v22.14.0"))
    sys.exit(0)

if TOOL == "ruff":
    if argv and argv[0] == "format":
        out = cfg.get("ruff_format_out", "")
        if out:
            print(out)
        sys.exit(cfg.get("ruff_format_rc", 0))
    if "--select" in argv:
        out_path = _opt_value(argv, "-o")
        if out_path:
            Path(out_path).write_text(cfg.get("ruff_select_json", "[]"), encoding="utf-8")
        out = cfg.get("ruff_select_out", "")
        if out:
            print(out)
        sys.exit(cfg.get("ruff_select_rc", 0))
    out = cfg.get("ruff_ignore_out", "")
    if out:
        print(out)
    sys.exit(cfg.get("ruff_ignore_rc", 0))

if TOOL == "mypy":
    print(cfg.get("mypy_out", "Success: no issues found in 1 source file"))
    sys.exit(cfg.get("mypy_rc", 0))

if TOOL == "pytest":
    signal_file = cfg.get("pytest_signal_file")
    wait_file = cfg.get("pytest_wait_file")
    if signal_file:
        Path(signal_file).write_text("started", encoding="utf-8")
    if wait_file:
        deadline = time.monotonic() + 10.0
        while not Path(wait_file).exists() and time.monotonic() < deadline:
            time.sleep(0.05)

    mutate = cfg.get("pytest_mutate_file")
    if mutate:
        target = Path(mutate["path"])
        target.write_text(mutate["content"], encoding="utf-8")

    junit_path = _opt_value(argv, "--junitxml")
    if junit_path and cfg.get("pytest_write_xml", True):
        default_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<testsuites><testsuite name="pytest" tests="10" failures="0" '
            'errors="0" skipped="1"></testsuite></testsuites>'
        )
        Path(junit_path).write_text(cfg.get("pytest_xml", default_xml), encoding="utf-8")

    out = cfg.get("pytest_out", "9 passed, 1 skipped in 0.10s")
    if out:
        print(out)
    sys.exit(cfg.get("pytest_rc", 0))

if TOOL == "npx":
    sub = argv[0] if argv else ""
    if sub == "eslint":
        out_path = _opt_value(argv, "-o")
        if out_path:
            default_eslint = json.dumps([{{"errorCount": 0, "warningCount": 0}}])
            Path(out_path).write_text(cfg.get("eslint_json", default_eslint), encoding="utf-8")
        out = cfg.get("eslint_out", "")
        if out:
            print(out)
        sys.exit(cfg.get("eslint_rc", 0))

    if sub == "vitest":
        json_path = _opt_value(argv, "--outputFile.json")
        if json_path and cfg.get("vitest_write_json", True):
            default_vitest = json.dumps(
                {{
                    "numTotalTestSuites": 1,
                    "numPassedTestSuites": 1,
                    "numFailedTestSuites": 0,
                    "numPendingTestSuites": 0,
                    "numTotalTests": 5,
                    "numPassedTests": 4,
                    "numFailedTests": 0,
                    "numPendingTests": 1,
                    "numTodoTests": 0,
                    "success": True,
                    "testResults": [],
                }}
            )
            Path(json_path).write_text(cfg.get("vitest_json", default_vitest), encoding="utf-8")
        out = cfg.get("vitest_out", "Test Files  1 passed (1)\\n     Tests  4 passed | 1 skipped (5)")
        if out:
            print(out)
        sys.exit(cfg.get("vitest_rc", 0))

    if sub == "tsc":
        out = cfg.get("tsc_out", "")
        if out:
            print(out)
        sys.exit(cfg.get("tsc_rc", 0))

    sys.exit(1)

if TOOL == "npm":
    out = cfg.get("build_out", "built in 0.10s")
    if out:
        print(out)
    sys.exit(cfg.get("build_rc", 0))

sys.exit(1)
"""


@functools.cache
def _herramienta_compartida() -> str:
    carpeta = Path(tempfile.mkdtemp(prefix="herramientas-falsas-"))
    atexit.register(shutil.rmtree, carpeta, ignore_errors=True)
    script = carpeta / "fake_tool"
    script.write_text(_FAKE_TOOL_TEMPLATE.format(python_exe=sys.executable), encoding="utf-8")
    script.chmod(0o755)
    return str(script)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git_env() -> dict[str, str]:
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "GIT_AUTHOR_NAME": "Test Bot",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Bot",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    return env


def _git(repo: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        env=_git_env(),
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT,
        check=True,
    )
    return res.stdout.strip()


@dataclass
class EntornoCierre:
    repo: Path
    fake_bin: Path
    sys_bin: Path
    site_packages: Path
    config_path: Path
    log_path: Path

    def set_config(self, **updates: Any) -> None:
        current = json.loads(self.config_path.read_text(encoding="utf-8"))
        current.update(updates)
        self.config_path.write_text(json.dumps(current), encoding="utf-8")

    def reset_config(self) -> None:
        self.config_path.write_text("{}", encoding="utf-8")

    def clear_calls(self) -> None:
        self.log_path.write_text("", encoding="utf-8")

    def calls(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        lines = [
            line for line in self.log_path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]
        return [json.loads(line) for line in lines]

    def suite_calls(self) -> list[dict[str, Any]]:
        """Llamadas a herramientas de suite (excluye `node --version` de la huella)."""
        return [c for c in self.calls() if c["tool"] != "node"]

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        base = _git_env()
        base["PATH"] = f"{self.fake_bin}:{self.sys_bin}"
        if extra:
            base.update(extra)
        return base

    def run(
        self,
        *args: str,
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        assert CIERRE_SCRIPT.is_file(), f"Falta el script bajo prueba: {CIERRE_SCRIPT}"
        return subprocess.run(
            [sys.executable, str(CIERRE_SCRIPT), *args],
            cwd=str(cwd or self.repo),
            env=self.env(extra_env),
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT,
            check=False,
        )

    def git_cierre_dir(self) -> Path:
        raw = Path(_git(self.repo, "rev-parse", "--git-path", "cierre"))
        return raw if raw.is_absolute() else self.repo / raw


def _crear_entorno(
    tmp_path: Path,
    *,
    branch: str = "change/demo",
    con_tsconfig_e2e: bool = True,
    con_cambio_dir: bool = True,
) -> EntornoCierre:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", branch)

    # Estructura mínima del repositorio
    (repo / ".gitignore").write_text("backend/.env*\nfrontend/.env*\n", encoding="utf-8")
    (repo / ".github" / "scripts").mkdir(parents=True)
    shutil.copy2(CI_BASELINE_SCRIPT, repo / ".github" / "scripts" / "ci_baseline.py")
    (repo / ".github" / "ci-baseline.json").write_text(
        json.dumps({"mypy": 0, "ruff": 0, "eslint": 0}), encoding="utf-8"
    )
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "backend-ci.yml").write_text(
        "name: Backend CI\n", encoding="utf-8"
    )
    (repo / "docs" / "diseno").mkdir(parents=True)
    (repo / "docs" / "diseno" / "baseline-colores.json").write_text("{}", encoding="utf-8")

    (repo / "backend" / "tests").mkdir(parents=True)
    (repo / "backend" / "app.py").write_text(
        "def suma(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8"
    )
    (repo / "backend" / "tests" / "test_dummy.py").write_text(
        "def test_ok() -> None:\n    assert True\n", encoding="utf-8"
    )

    (repo / "frontend" / "src").mkdir(parents=True)
    (repo / "frontend" / "src" / "App.tsx").write_text(
        "export const App = () => null;\n", encoding="utf-8"
    )
    (repo / "frontend" / "e2e").mkdir(parents=True)
    (repo / "frontend" / "e2e" / "demo.spec.ts").write_text("// e2e\n", encoding="utf-8")
    if con_tsconfig_e2e:
        (repo / "frontend" / "tsconfig.e2e.json").write_text("{}\n", encoding="utf-8")
    (repo / "frontend" / "node_modules").mkdir(parents=True)
    (repo / "frontend" / "node_modules" / ".package-lock.json").write_text(
        '{"name": "frontend", "lockfileVersion": 3}\n', encoding="utf-8"
    )

    if con_cambio_dir and branch.startswith("change/"):
        cambio = branch.removeprefix("change/")
        (repo / "openspec" / "changes" / cambio).mkdir(parents=True)
        (repo / "openspec" / "changes" / cambio / "tasks.md").write_text(
            "# Tasks\n", encoding="utf-8"
        )

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit inicial")

    # Herramientas falsas y entorno aislado
    venv_root = tmp_path / "fake_env"
    fake_bin = venv_root / "bin"
    fake_bin.mkdir(parents=True)
    site_packages = venv_root / "lib" / "python3.13" / "site-packages"
    site_packages.mkdir(parents=True)
    (site_packages / "pkg_demo-1.0.dist-info").mkdir()

    sys_bin = tmp_path / "sys_bin"
    sys_bin.mkdir()
    git_bin = shutil.which("git")
    assert git_bin is not None, "git es necesario para los tests de cierre"
    (sys_bin / "git").symlink_to(git_bin)

    config_path = tmp_path / "fake_config.json"
    config_path.write_text("{}", encoding="utf-8")
    log_path = tmp_path / "fake_calls.jsonl"
    log_path.write_text("", encoding="utf-8")

    for tool in ("ruff", "mypy", "pytest", "npx", "npm", "node"):
        (fake_bin / tool).symlink_to(_herramienta_compartida())

    return EntornoCierre(
        repo=repo,
        fake_bin=fake_bin,
        sys_bin=sys_bin,
        site_packages=site_packages,
        config_path=config_path,
        log_path=log_path,
    )


def _salida(res: subprocess.CompletedProcess[str]) -> str:
    return res.stdout + "\n" + res.stderr


# ---------------------------------------------------------------------------
# Coherencia entre el CI y el script (tarea 3 / D3)
# ---------------------------------------------------------------------------


def test_ci_y_script_usan_mismos_codigos_ruff_y_cobertura_80() -> None:
    """CI y cierre.py deben usar los mismos códigos de ruff y el mismo mínimo del 80 %."""
    assert CIERRE_SCRIPT.is_file(), f"Falta {CIERRE_SCRIPT}"
    ci_text = BACKEND_CI_YML.read_text(encoding="utf-8")
    script_text = CIERRE_SCRIPT.read_text(encoding="utf-8")

    ci_ignore = re.search(r"--extend-ignore\s+([A-Z0-9,]+)", ci_text)
    ci_select = re.search(r"--select\s+([A-Z0-9,]+)", ci_text)
    assert ci_ignore is not None and ci_select is not None
    assert set(ci_ignore.group(1).split(",")) == set(ci_select.group(1).split(","))
    codigos_ci = ci_ignore.group(1)

    assert codigos_ci in script_text, (
        f"cierre.py debe usar los mismos códigos de ruff que backend-ci.yml ({codigos_ci})"
    )
    assert "--cov-fail-under=80" in ci_text
    assert "--cov-fail-under=80" in script_text


# ---------------------------------------------------------------------------
# Requirement: Una orden para el cierre
# ---------------------------------------------------------------------------


def test_todo_verde_muestra_resumen_y_codigo_cero(tmp_path: Path) -> None:
    """Scenario: Todo verde."""
    env = _crear_entorno(tmp_path)
    res = env.run()
    out = _salida(res)

    assert res.returncode == 0, out
    assert "pytest: verde" in out
    assert "vitest: verde" in out
    assert "9 pasan" in out
    assert "4 pasan" in out
    assert "cierre rápido: pytest 9 · vitest 4 · omitidos 2 · integración no lanzada" in out

    herramientas = [c["tool"] for c in env.suite_calls()]
    assert "ruff" in herramientas
    assert "mypy" in herramientas
    assert "pytest" in herramientas
    assert "npx" in herramientas
    assert "npm" in herramientas


def test_tipos_e2e_no_aplica_sin_tsconfig_e2e(tmp_path: Path) -> None:
    """D3: tipos-e2e se muestra como no aplica si falta frontend/tsconfig.e2e.json."""
    env = _crear_entorno(tmp_path, con_tsconfig_e2e=False)
    res = env.run()
    out = _salida(res)

    assert res.returncode == 0, out
    assert "tipos-e2e: no aplica" in out
    tsc_calls = [c for c in env.suite_calls() if c["tool"] == "npx" and c["argv"][:1] == ["tsc"]]
    assert tsc_calls == []


def test_fallo_en_una_suite_no_detiene_las_demas_y_muestra_ultimas_30_lineas(
    tmp_path: Path,
) -> None:
    """Scenario: Una comprobación falla."""
    env = _crear_entorno(tmp_path)
    lineas = "\n".join(f"error-linea-{i:02d}" for i in range(1, 46))
    env.set_config(ruff_format_rc=1, ruff_format_out=lineas)

    res = env.run()
    out = _salida(res)

    assert res.returncode == 1, out
    assert "estatico: ROJO" in out
    assert "error-linea-45" in out
    assert "error-linea-16" in out
    assert "error-linea-01" not in out

    # Las demás suites se ejecutan igualmente
    herramientas = {c["tool"] for c in env.suite_calls()}
    assert {"ruff", "pytest", "npx", "npm"} <= herramientas


def test_linea_base_decide_en_ruff_mypy_y_eslint(tmp_path: Path) -> None:
    """D3: el código de salida de ruff --select, mypy y eslint no decide; decide ci_baseline.py."""
    env = _crear_entorno(tmp_path)
    env.set_config(
        ruff_select_rc=1,
        ruff_select_json="[]",
        mypy_rc=1,
        mypy_out="Success: no issues found in 1 source file",
        eslint_rc=1,
        eslint_json=json.dumps([{"errorCount": 0, "warningCount": 0}]),
    )

    res = env.run()
    assert res.returncode == 0, _salida(res)


def test_pytest_cero_tests_cuenta_como_fallo(tmp_path: Path) -> None:
    """Scenario: No se ejecutó ningún test (pytest con 0 tests pasados)."""
    env = _crear_entorno(tmp_path)
    env.set_config(
        pytest_rc=0,
        pytest_xml='<testsuites><testsuite tests="2" failures="0" errors="0" skipped="2"/></testsuites>',
    )

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "pytest: ROJO" in out


def test_pytest_informe_ilegible_cuenta_como_fallo(tmp_path: Path) -> None:
    """Scenario: No se ejecutó ningún test (informe JUnit ilegible)."""
    env = _crear_entorno(tmp_path)
    env.set_config(pytest_rc=0, pytest_xml="<<<no es xml>>>")

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "pytest: ROJO" in out


def test_vitest_cero_tests_cuenta_como_fallo(tmp_path: Path) -> None:
    """Scenario: No se ejecutó ningún test (Vitest con 0 tests pasados)."""
    env = _crear_entorno(tmp_path)
    env.set_config(
        vitest_rc=0,
        vitest_json=json.dumps(
            {
                "numTotalTests": 0,
                "numPassedTests": 0,
                "numFailedTests": 0,
                "numPendingTests": 0,
                "numTodoTests": 0,
                "success": True,
            }
        ),
    )

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "vitest: ROJO" in out


def test_vitest_informe_ilegible_cuenta_como_fallo(tmp_path: Path) -> None:
    """Scenario: No se ejecutó ningún test (informe JSON de Vitest ilegible)."""
    env = _crear_entorno(tmp_path)
    env.set_config(vitest_rc=0, vitest_json="{roto")

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "vitest: ROJO" in out


def test_herramienta_ausente_falla_y_la_nombra(tmp_path: Path) -> None:
    """Scenario: Falta una herramienta."""
    env = _crear_entorno(tmp_path)
    (env.fake_bin / "mypy").unlink()

    res = env.run()
    out = _salida(res)

    assert res.returncode == 1, out
    assert "estatico: ROJO" in out
    assert "mypy" in out
    assert "Traceback" not in out
    # Las demás suites siguen ejecutándose
    assert any(c["tool"] == "pytest" for c in env.suite_calls())


def test_pytest_se_lanza_sin_integracion_y_sin_database_url(tmp_path: Path) -> None:
    """Scenario: La base de datos no se toca."""
    env = _crear_entorno(tmp_path)
    res = env.run(
        extra_env={
            "DATABASE_URL": CENTINELA_DB_URL,
            "TEST_DATABASE_URL": PERMITIDA_DB_URL,
        }
    )
    assert res.returncode == 0, _salida(res)

    pytest_calls = [c for c in env.suite_calls() if c["tool"] == "pytest"]
    assert len(pytest_calls) == 1
    call = pytest_calls[0]
    assert "-m" in call["argv"]
    idx = call["argv"].index("-m")
    assert call["argv"][idx + 1] == "not integration"
    assert call["env"]["DATABASE_URL"] == ""
    assert call["env"]["TEST_DATABASE_URL"] is None


# ---------------------------------------------------------------------------
# Requirement: Reutilizar solo lo que sigue valiendo
# ---------------------------------------------------------------------------


def test_segundo_cierre_sin_cambios_reutiliza_todas_las_suites(tmp_path: Path) -> None:
    """Scenario: Nada ha cambiado."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    assert env.suite_calls() == [], f"No debía relanzar nada, lanzó: {env.suite_calls()}"
    for suite in ("estatico", "pytest", "eslint", "vitest", "build", "tipos-e2e"):
        assert f"{suite}: reutilizado" in out2


def test_cambio_en_e2e_no_relanza_suites_backend(tmp_path: Path) -> None:
    """Scenario: Cambia una parte (tocar frontend/e2e/ no relanza backend)."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    (env.repo / "frontend" / "e2e" / "demo.spec.ts").write_text("// modificado\n", encoding="utf-8")
    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    assert "estatico: reutilizado" in out2
    assert "pytest: reutilizado" in out2
    tools = {c["tool"] for c in env.suite_calls()}
    assert "ruff" not in tools
    assert "mypy" not in tools
    assert "pytest" not in tools
    assert "npx" in tools
    assert "npm" in tools


def test_cambio_en_frontend_src_relanza_pytest_pero_no_estatico(tmp_path: Path) -> None:
    """D3: frontend/src está en las entradas de pytest, no en las de estatico."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    (env.repo / "frontend" / "src" / "App.tsx").write_text(
        "export const App = () => 'v2';\n", encoding="utf-8"
    )
    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    assert "estatico: reutilizado" in out2
    assert "pytest: verde" in out2
    tools = {c["tool"] for c in env.suite_calls()}
    assert "pytest" in tools
    assert "ruff" not in tools
    assert "mypy" not in tools


def test_fichero_sin_seguimiento_invalida_su_suite(tmp_path: Path) -> None:
    """Scenario: Fichero nuevo sin seguimiento."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    (env.repo / "backend" / "sin_seguimiento.py").write_text("X = 1\n", encoding="utf-8")
    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    tools = {c["tool"] for c in env.suite_calls()}
    assert {"ruff", "mypy", "pytest"} <= tools
    assert "npx" not in tools
    assert "npm" not in tools


def test_fichero_borrado_invalida_su_suite(tmp_path: Path) -> None:
    """Scenario: Fichero borrado."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    (env.repo / "backend" / "app.py").unlink()
    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    tools = {c["tool"] for c in env.suite_calls()}
    assert {"ruff", "mypy", "pytest"} <= tools
    assert "npx" not in tools
    assert "npm" not in tools


def test_cambio_en_dotenv_invalida_y_no_filtra_secretos(tmp_path: Path) -> None:
    """Scenario: Cambian las dependencias o la configuración local (.env sin fugas)."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    secreto = "SECRETO_SUPER_PRIVADO_987654321"
    (env.repo / "backend" / ".env").write_text(f"API_KEY={secreto}\n", encoding="utf-8")
    env.clear_calls()
    res2 = env.run()
    out2 = _salida(res2)

    assert res2.returncode == 0, out2
    assert len(env.suite_calls()) > 0
    assert secreto not in out2

    cierre_dir = env.git_cierre_dir()
    if cierre_dir.exists():
        for fichero in cierre_dir.rglob("*"):
            if fichero.is_file():
                contenido = fichero.read_text(encoding="utf-8", errors="ignore")
                assert secreto not in contenido


def test_cambio_en_dependencias_invalida_suites(tmp_path: Path) -> None:
    """Scenario: Cambian las dependencias instaladas (dist-info y package-lock)."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    # Cambia paquete Python (dist-info junto al pytest falso)
    (env.site_packages / "nuevo_paquete-2.0.dist-info").mkdir()
    env.clear_calls()
    res_py = env.run()
    assert res_py.returncode == 0, _salida(res_py)
    assert any(c["tool"] == "pytest" for c in env.suite_calls())

    # Cambia lockfile de node_modules
    (env.repo / "frontend" / "node_modules" / ".package-lock.json").write_text(
        '{"name": "frontend", "lockfileVersion": 3, "packages": {"a": {}}}\n',
        encoding="utf-8",
    )
    env.clear_calls()
    res_node = env.run()
    assert res_node.returncode == 0, _salida(res_node)
    assert any(c["tool"] == "npx" for c in env.suite_calls())


def test_commit_del_mismo_contenido_mantiene_cierre_valido(tmp_path: Path) -> None:
    """Scenario: Commit de lo mismo."""
    env = _crear_entorno(tmp_path)
    (env.repo / "backend" / "app.py").write_text("X = 42\n", encoding="utf-8")
    assert env.run().returncode == 0

    _git(env.repo, "add", "backend/app.py")
    _git(env.repo, "commit", "-m", "actualiza app")

    env.clear_calls()
    res2 = env.run()
    assert res2.returncode == 0, _salida(res2)
    assert env.suite_calls() == []


def test_commit_de_borrado_y_renombrado_mantiene_cierre_valido(tmp_path: Path) -> None:
    """Scenario: Commit de lo mismo (borrando y renombrando ficheros de las entradas)."""
    env = _crear_entorno(tmp_path)
    (env.repo / "backend" / "app.py").unlink()
    (env.repo / "frontend" / "e2e" / "demo.spec.ts").rename(
        env.repo / "frontend" / "e2e" / "renombrado.spec.ts"
    )
    assert env.run().returncode == 0

    _git(env.repo, "add", "-A")
    _git(env.repo, "commit", "-m", "borra app y renombra spec")

    env.clear_calls()
    res_estado = env.run("--estado")
    assert res_estado.returncode == 0, _salida(res_estado)
    res2 = env.run()
    assert res2.returncode == 0, _salida(res2)
    assert env.suite_calls() == []


def test_resultado_rojo_no_se_guarda_y_se_relanza(tmp_path: Path) -> None:
    """Scenario: Resultado rojo."""
    env = _crear_entorno(tmp_path)
    env.set_config(eslint_json=json.dumps([{"errorCount": 2, "warningCount": 0}]))
    assert env.run().returncode == 1

    env.clear_calls()
    res2 = env.run()
    assert res2.returncode == 1, _salida(res2)
    eslint_calls = [
        c for c in env.suite_calls() if c["tool"] == "npx" and c["argv"][:1] == ["eslint"]
    ]
    assert len(eslint_calls) == 1
    assert not any(c["tool"] == "pytest" for c in env.suite_calls())


def test_rojo_despues_de_verde_borra_el_verde_guardado(tmp_path: Path) -> None:
    """Scenario: Rojo después de un verde."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    # Completo rojo sobre el mismo código borra el verde previo de pytest
    env.set_config(pytest_rc=1)
    assert env.run("--completo").returncode == 1

    # Ahora ni --estado lo da por bueno ni un rápido lo reutiliza
    env.reset_config()
    estado = env.run("--estado")
    assert estado.returncode == 1, _salida(estado)

    env.clear_calls()
    res_rapido = env.run()
    assert res_rapido.returncode == 0, _salida(res_rapido)
    assert any(c["tool"] == "pytest" for c in env.suite_calls())


def test_registro_danado_o_incompleto_se_recalcula_sin_error(tmp_path: Path) -> None:
    """Scenario: Registro dañado."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    cierre_dir = env.git_cierre_dir()
    (cierre_dir / "pytest.json").write_text("{json roto", encoding="utf-8")
    (cierre_dir / "eslint.json").write_text(json.dumps({"huella": "incompleto"}), encoding="utf-8")

    env.clear_calls()
    res2 = env.run()
    assert res2.returncode == 0, _salida(res2)
    assert any(c["tool"] == "pytest" for c in env.suite_calls())
    assert any(c["tool"] == "npx" and c["argv"][:1] == ["eslint"] for c in env.suite_calls())
    assert not any(c["tool"] == "ruff" for c in env.suite_calls())


# ---------------------------------------------------------------------------
# Requirement: Cierre rápido y completo
# ---------------------------------------------------------------------------


def test_completo_vale_para_rapido(tmp_path: Path) -> None:
    """Scenario: El completo vale para el rápido."""
    env = _crear_entorno(tmp_path)
    res_completo = env.run("--completo")
    out_completo = _salida(res_completo)
    assert res_completo.returncode == 0, out_completo
    assert "cierre completo:" in out_completo

    pytest_calls = [c for c in env.suite_calls() if c["tool"] == "pytest"]
    vitest_calls = [
        c for c in env.suite_calls() if c["tool"] == "npx" and c["argv"][:1] == ["vitest"]
    ]
    assert "--cov=." in pytest_calls[0]["argv"]
    assert "--cov-fail-under=80" in pytest_calls[0]["argv"]
    assert "--coverage" in vitest_calls[0]["argv"]

    env.clear_calls()
    res_rapido = env.run()
    assert res_rapido.returncode == 0, _salida(res_rapido)
    assert env.suite_calls() == []


def test_rapido_no_vale_para_completo(tmp_path: Path) -> None:
    """Scenario: El rápido no vale para el completo."""
    env = _crear_entorno(tmp_path)
    res_rapido = env.run()
    assert res_rapido.returncode == 0, _salida(res_rapido)

    pytest_rapido = [c for c in env.suite_calls() if c["tool"] == "pytest"][0]
    vitest_rapido = [
        c for c in env.suite_calls() if c["tool"] == "npx" and c["argv"][:1] == ["vitest"]
    ][0]
    assert "--no-cov" in pytest_rapido["argv"]
    assert "--coverage" not in vitest_rapido["argv"]

    env.clear_calls()
    res_completo = env.run("--completo")
    out_completo = _salida(res_completo)
    assert res_completo.returncode == 0, out_completo

    # Solo se relanzan pytest y vitest; las demás se reutilizan
    relanzadas = env.suite_calls()
    assert any(c["tool"] == "pytest" for c in relanzadas)
    assert any(c["tool"] == "npx" and c["argv"][:1] == ["vitest"] for c in relanzadas)
    assert not any(c["tool"] == "ruff" for c in relanzadas)
    assert not any(c["tool"] == "mypy" for c in relanzadas)
    assert not any(c["tool"] == "npm" for c in relanzadas)
    assert not any(
        c["tool"] == "npx" and c["argv"][:1] in (["eslint"], ["tsc"]) for c in relanzadas
    )


# ---------------------------------------------------------------------------
# Requirement: Resultados fiables en paralelo
# ---------------------------------------------------------------------------


def test_fichero_cambiado_durante_ejecucion_invalida_y_no_guarda(tmp_path: Path) -> None:
    """Scenario: Cambia un fichero a mitad."""
    env = _crear_entorno(tmp_path)
    env.set_config(
        pytest_mutate_file={
            "path": str(env.repo / "backend" / "app.py"),
            "content": "def suma(a: int, b: int) -> int:\n    return a + b + 1\n",
        }
    )

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "cambiaron durante la ejecución" in out

    # El resultado de pytest no se guardó
    env.reset_config()
    env.clear_calls()
    res2 = env.run()
    assert res2.returncode == 0, _salida(res2)
    assert any(c["tool"] == "pytest" for c in env.suite_calls())


def test_segundo_cierre_simultaneo_sale_con_codigo_2(tmp_path: Path) -> None:
    """Scenario: Otro cierre en marcha."""
    assert CIERRE_SCRIPT.is_file(), f"Falta el script bajo prueba: {CIERRE_SCRIPT}"
    env = _crear_entorno(tmp_path)
    signal_file = tmp_path / "en_marcha.signal"
    release_file = tmp_path / "liberar.signal"
    env.set_config(
        pytest_signal_file=str(signal_file),
        pytest_wait_file=str(release_file),
    )

    proc1 = subprocess.Popen(
        [sys.executable, str(CIERRE_SCRIPT)],
        cwd=str(env.repo),
        env=env.env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10.0
        while not signal_file.exists() and time.monotonic() < deadline:
            assert proc1.poll() is None, (
                f"El primer cierre terminó antes de arrancar pytest: {proc1.communicate()}"
            )
            time.sleep(0.05)
        assert signal_file.exists(), "El primer cierre nunca llegó a ejecutar pytest"

        calls_antes = len(env.suite_calls())
        res2 = env.run()
        assert res2.returncode == 2, _salida(res2)
        assert len(env.suite_calls()) == calls_antes
    finally:
        release_file.write_text("ok", encoding="utf-8")
        out1, err1 = proc1.communicate(timeout=SUBPROCESS_TIMEOUT)

    assert proc1.returncode == 0, f"{out1}\n{err1}"


def test_registro_sin_permiso_ejecuta_y_avisa(tmp_path: Path) -> None:
    """Scenario: No se puede guardar."""
    env = _crear_entorno(tmp_path)
    cierre_dir = env.git_cierre_dir()
    cierre_dir.mkdir(parents=True, exist_ok=True)
    cierre_dir.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        res = env.run()
        out = _salida(res)
        assert res.returncode == 0, out
        assert "no se pudo guardar" in out
        assert len(env.suite_calls()) > 0

        estado = env.run("--estado")
        assert estado.returncode == 1, _salida(estado)
    finally:
        cierre_dir.chmod(0o755)


# ---------------------------------------------------------------------------
# Requirement: Consultar sin ejecutar (--estado)
# ---------------------------------------------------------------------------


def test_estado_valido_devuelve_cero_y_arbol_sin_ejecutar_suites(tmp_path: Path) -> None:
    """Scenario: Cierre válido."""
    env = _crear_entorno(tmp_path)
    assert env.run().returncode == 0

    arbol = _git(env.repo, "rev-parse", "--short", "HEAD^{tree}")
    env.clear_calls()
    res = env.run("--estado")
    out = _salida(res)

    assert res.returncode == 0, out
    assert env.suite_calls() == []
    assert f"árbol {arbol}" in out
    assert "integración no lanzada" in out

    # --estado --completo exige nivel completo
    res_comp_falta = env.run("--estado", "--completo")
    assert res_comp_falta.returncode == 1, _salida(res_comp_falta)
    assert env.suite_calls() == []

    assert env.run("--completo").returncode == 0
    env.clear_calls()
    res_comp_ok = env.run("--estado", "--completo")
    assert res_comp_ok.returncode == 0, _salida(res_comp_ok)
    assert env.suite_calls() == []


def test_estado_con_arbol_sucio_o_suite_pendiente_falla_sin_ejecutar(tmp_path: Path) -> None:
    """Scenario: Falta algo."""
    env = _crear_entorno(tmp_path)

    # Sin cierre previo
    res_sin_cierre = env.run("--estado")
    out_sin_cierre = _salida(res_sin_cierre)
    assert res_sin_cierre.returncode == 1, out_sin_cierre
    assert env.suite_calls() == []
    assert "pytest" in out_sin_cierre

    # Con cierre verde pero árbol sucio
    assert env.run().returncode == 0
    (env.repo / "backend" / "app.py").write_text("X = 99\n", encoding="utf-8")
    env.clear_calls()
    res_sucio = env.run("--estado")
    assert res_sucio.returncode == 1, _salida(res_sucio)
    assert env.suite_calls() == []


# ---------------------------------------------------------------------------
# Requirement: Tests bloqueados intactos (D6)
# ---------------------------------------------------------------------------


def test_candado_valido_con_comentarios_permite_ejecutar(tmp_path: Path) -> None:
    """D6: tests.lock válido con comentarios e inline comments permite ejecutar."""
    env = _crear_entorno(tmp_path)
    test_file = env.repo / "backend" / "tests" / "test_dummy.py"
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(
        f"# comentario\n\nbackend/tests/test_dummy.py  {_sha256(test_file)}  # ok\n",
        encoding="utf-8",
    )

    res = env.run()
    assert res.returncode == 0, _salida(res)
    assert len(env.suite_calls()) > 0


def test_candado_fichero_cambiado_falla_sin_ejecutar_suites(tmp_path: Path) -> None:
    """Scenario: Un test bloqueado cambió o falta (CAMBIADO)."""
    env = _crear_entorno(tmp_path)
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(f"backend/tests/test_dummy.py  {'0' * 64}\n", encoding="utf-8")

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "CAMBIADO backend/tests/test_dummy.py" in out
    assert env.suite_calls() == []


def test_candado_fichero_falta_falla_sin_ejecutar_suites(tmp_path: Path) -> None:
    """Scenario: Un test bloqueado cambió o falta (FALTA)."""
    env = _crear_entorno(tmp_path)
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(f"backend/tests/no_existe.py  {'a' * 64}\n", encoding="utf-8")

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "FALTA backend/tests/no_existe.py" in out
    assert env.suite_calls() == []


def test_candado_sin_hash_falla_y_senala_fichero(tmp_path: Path) -> None:
    """Scenario: Anotación incompleta (SIN HASH)."""
    env = _crear_entorno(tmp_path)
    test_file = env.repo / "backend" / "tests" / "test_dummy.py"
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(
        f"backend/tests/test_dummy.py  {_sha256(test_file)}\nbackend/tests/sin_hash.py\n",
        encoding="utf-8",
    )

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "SIN HASH backend/tests/sin_hash.py" in out
    assert env.suite_calls() == []


def test_candado_linea_danada_falla_y_senala_linea(tmp_path: Path) -> None:
    """Scenario: Anotación incompleta (LÍNEA DAÑADA)."""
    env = _crear_entorno(tmp_path)
    test_file = env.repo / "backend" / "tests" / "test_dummy.py"
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(
        f"# encabezado\nbackend/tests/test_dummy.py  {_sha256(test_file)}\n"
        "backend/tests/test_dummy.py  hash_invalido\n",
        encoding="utf-8",
    )

    res = env.run()
    out = _salida(res)
    assert res.returncode == 1, out
    assert "LÍNEA DAÑADA 3" in out
    assert env.suite_calls() == []


def test_candado_sin_tests_bloqueados_o_fuera_de_rama_cambio_continua(tmp_path: Path) -> None:
    """Scenario: Cambio sin tests bloqueados (y rama que no es change/*)."""
    env_cambio = _crear_entorno(tmp_path / "c1", branch="change/demo")
    res_sin_lock = env_cambio.run()
    out_sin_lock = _salida(res_sin_lock)
    assert res_sin_lock.returncode == 0, out_sin_lock
    assert "candado: sin tests bloqueados" in out_sin_lock

    env_main = _crear_entorno(tmp_path / "c2", branch="main", con_cambio_dir=False)
    res_main = env_main.run()
    out_main = _salida(res_main)
    assert res_main.returncode == 0, out_main
    assert "candado: no aplica" in out_main


def test_candado_se_comprueba_tambien_en_estado(tmp_path: Path) -> None:
    """D6: el candado se comprueba siempre, también en --estado."""
    env = _crear_entorno(tmp_path)
    test_file = env.repo / "backend" / "tests" / "test_dummy.py"
    lock = env.repo / "openspec" / "changes" / "demo" / "tests.lock"
    lock.write_text(f"backend/tests/test_dummy.py  {_sha256(test_file)}\n", encoding="utf-8")
    _git(env.repo, "add", ".")
    _git(env.repo, "commit", "-m", "bloquea test")
    assert env.run().returncode == 0

    lock.write_text(f"backend/tests/test_dummy.py  {'f' * 64}\n", encoding="utf-8")
    env.clear_calls()
    res = env.run("--estado")
    out = _salida(res)
    assert res.returncode == 1, out
    assert "CAMBIADO backend/tests/test_dummy.py" in out
    assert env.suite_calls() == []


def test_candado_con_cambio_inexistente_sale_con_codigo_2(tmp_path: Path) -> None:
    """D6: --cambio con una carpeta que no existe sale con código 2."""
    env = _crear_entorno(tmp_path)
    res = env.run("--cambio", "no-existe")
    assert res.returncode == 2, _salida(res)
    assert env.suite_calls() == []


def test_fuera_de_repositorio_git_sale_con_codigo_2(tmp_path: Path) -> None:
    """D3: fuera de un repositorio git sale con código 2."""
    assert CIERRE_SCRIPT.is_file(), f"Falta el script bajo prueba: {CIERRE_SCRIPT}"
    carpeta_sin_git = tmp_path / "sin_git"
    carpeta_sin_git.mkdir()
    res = subprocess.run(
        [sys.executable, str(CIERRE_SCRIPT)],
        cwd=str(carpeta_sin_git),
        env=_git_env(),
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT,
        check=False,
    )
    assert res.returncode == 2, _salida(res)
