"""Tests adversariales para el hook `pre-push` (specs/operacion-produccion/spec.md y D1).

Ejecutan `git push` real contra un remoto `--bare` temporal en `tmp_path`,
con el hook real copiado, `core.hooksPath` configurado solo en el repositorio
temporal y un `ci_verde.py` falso que anota sus argumentos. Nunca llaman a
GitHub ni tocan ningún remoto real ni la configuración git del clon real.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import subprocess

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
HOOK_SRC = REPO_ROOT / ".github" / "scripts" / "hooks" / "pre-push"

FAKE_CI_VERDE = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

log_path = Path(os.environ["FAKE_CI_LOG"])
stdin_data = sys.stdin.read()
entry = {"argv": sys.argv[1:], "stdin": stdin_data}
with log_path.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(entry) + "\\n")

stdout_text = os.environ.get("FAKE_CI_STDOUT", "")
stderr_text = os.environ.get("FAKE_CI_STDERR", "")
if stdout_text:
    sys.stdout.write(stdout_text)
if stderr_text:
    sys.stderr.write(stderr_text)
sys.exit(int(os.environ.get("FAKE_CI_EXIT_CODE", "0")))
"""


def _git(
    cwd: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )


def _git_ok(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    proc = _git(cwd, *args, env=env)
    assert proc.returncode == 0, f"git {' '.join(args)} falló: {proc.stderr}"
    return proc.stdout.strip()


def _remote_ref(remote: Path, ref: str) -> str | None:
    proc = _git(remote, "rev-parse", "--verify", "--quiet", ref)
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _commit_file(repo: Path, rel_path: str, content: str, message: str) -> str:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git_ok(repo, "add", rel_path)
    _git_ok(repo, "commit", "-q", "-m", message)
    return _git_ok(repo, "rev-parse", "HEAD")


def _read_ci_calls(log_path: Path) -> list[dict[str, object]]:
    if not log_path.exists():
        return []
    lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [json.loads(line) for line in lines]


def _setup_repos(tmp_path: Path) -> tuple[Path, Path, Path, str]:
    """Crea un remoto `--bare` y un repo local con el hook real y `ci_verde.py` falso."""
    assert HOOK_SRC.is_file(), f"El hook real {HOOK_SRC} no existe todavía"

    remote = tmp_path / "remote.git"
    local = tmp_path / "local"
    remote.mkdir()
    local.mkdir()

    _git_ok(remote, "init", "--bare", "-q")
    _git_ok(remote, "symbolic-ref", "HEAD", "refs/heads/main")

    _git_ok(local, "init", "-q", "-b", "main")
    _git_ok(local, "config", "user.email", "test@example.com")
    _git_ok(local, "config", "user.name", "Test")
    _git_ok(local, "remote", "add", "origin", str(remote))

    initial_sha = _commit_file(local, "README.md", "inicial\n", "feat: commit inicial")
    _git_ok(local, "push", "-q", "origin", "main")

    hooks_dir = local / ".github" / "scripts" / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_dst = hooks_dir / "pre-push"
    shutil.copy2(HOOK_SRC, hook_dst)
    hook_dst.chmod(hook_dst.stat().st_mode | stat.S_IXUSR)

    fake_ci = local / ".github" / "scripts" / "ci_verde.py"
    fake_ci.write_text(FAKE_CI_VERDE, encoding="utf-8")
    fake_ci.chmod(0o755)

    # core.hooksPath solo en el repositorio temporal
    _git_ok(local, "config", "core.hooksPath", ".github/scripts/hooks")

    log_path = tmp_path / "ci_calls.jsonl"
    return local, remote, log_path, initial_sha


def _push_env(
    log_path: Path,
    exit_code: int = 0,
    stdout: str = "Backend CI: verde\nFrontend CI: verde\nE2E: verde\n",
    stderr: str = "",
) -> dict[str, str]:
    env = os.environ.copy()
    env["FAKE_CI_LOG"] = str(log_path)
    env["FAKE_CI_EXIT_CODE"] = str(exit_code)
    env["FAKE_CI_STDOUT"] = stdout
    env["FAKE_CI_STDERR"] = stderr
    return env


def test_real_pre_push_hook_exists_and_is_executable() -> None:
    """El fichero real `.github/scripts/hooks/pre-push` existe y es ejecutable."""
    assert HOOK_SRC.is_file(), f"Falta el hook en {HOOK_SRC}"
    assert os.access(HOOK_SRC, os.X_OK), f"El hook {HOOK_SRC} debe tener permiso de ejecución"


def test_push_main_green_succeeds_and_updates_remote(tmp_path: Path) -> None:
    """Código 0 de `ci_verde.py`: la subida de `main` continúa y actualiza el remoto."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    new_sha = _commit_file(local, "app.txt", "v2\n", "feat: cambio verde")

    proc = _git(local, "push", "origin", "main", env=_push_env(log_path, exit_code=0))

    assert proc.returncode == 0, f"Debía permitir el push. stderr={proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == new_sha
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", new_sha]


def test_push_merge_commit_identical_to_green_branch_succeeds(tmp_path: Path) -> None:
    """Merge `--no-ff` de una rama verde: consulta el SHA del merge y sube si devuelve 0."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    _git_ok(local, "checkout", "-q", "-b", "change/rama-verde")
    _commit_file(local, "feature.txt", "ok\n", "feat: cambio en rama")
    _git_ok(local, "checkout", "-q", "main")
    _git_ok(local, "merge", "--no-ff", "-q", "change/rama-verde", "-m", "merge: rama verde")
    merge_sha = _git_ok(local, "rev-parse", "HEAD")

    proc = _git(local, "push", "origin", "main", env=_push_env(log_path, exit_code=0))

    assert proc.returncode == 0, f"Debía subir el merge verde. stderr={proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == merge_sha
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", merge_sha]


def test_push_main_not_green_blocks_and_preserves_remote(tmp_path: Path) -> None:
    """Código 1 (rojo/en curso/cancelado/sin ejecución): bloquea, no cambia el remoto y explica cómo salir."""
    local, remote, log_path, initial_sha = _setup_repos(tmp_path)
    new_sha = _commit_file(local, "app.txt", "roto\n", "feat: cambio sin verde")
    ci_output = "Backend CI: verde\nFrontend CI: rojo\nE2E: sin ejecución\n"

    proc = _git(
        local,
        "push",
        "origin",
        "main",
        env=_push_env(log_path, exit_code=1, stdout=ci_output),
    )
    combined = f"{proc.stdout}\n{proc.stderr}"
    lower = combined.lower()

    assert proc.returncode != 0, f"Debía bloquear con código 1. Salida: {combined}"
    assert _remote_ref(remote, "refs/heads/main") == initial_sha
    assert "Frontend CI: rojo" in combined
    assert "E2E: sin ejecución" in combined
    assert "falta ci verde" in lower
    assert "change/" in lower
    assert "--no-verify" in lower
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", new_sha]


@pytest.mark.parametrize("exit_code", [2, 127])
def test_push_main_unreachable_or_other_error_blocks_without_claiming_missing_ci(
    tmp_path: Path, exit_code: int
) -> None:
    """Código 2 u otro (p. ej. 127): bloquea, no cambia el remoto y no afirma que falte el CI."""
    local, remote, log_path, initial_sha = _setup_repos(tmp_path)
    new_sha = _commit_file(local, "app.txt", "v2\n", "feat: cambio con red caída")
    ci_output = "no se pudo consultar: timeout\n"

    proc = _git(
        local,
        "push",
        "origin",
        "main",
        env=_push_env(log_path, exit_code=exit_code, stdout=ci_output),
    )
    combined = f"{proc.stdout}\n{proc.stderr}"
    lower = combined.lower()

    assert proc.returncode != 0, f"Debía bloquear con código {exit_code}. Salida: {combined}"
    assert _remote_ref(remote, "refs/heads/main") == initial_sha
    assert "no se pudo comprobar" in lower
    assert "falta ci verde" not in lower
    assert "--no-verify" in lower
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", new_sha]


def test_push_main_from_another_branch_checks_pushed_sha_not_head(tmp_path: Path) -> None:
    """`git push origin main` lanzado desde otra rama comprueba el SHA de `main`, no `HEAD`."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    main_sha = _commit_file(local, "main_only.txt", "en main\n", "feat: commit en main")

    _git_ok(local, "checkout", "-q", "-b", "change/otra")
    other_sha = _commit_file(local, "other.txt", "en otra\n", "feat: commit en otra")
    assert other_sha != main_sha

    proc = _git(local, "push", "origin", "main", env=_push_env(log_path, exit_code=0))

    assert proc.returncode == 0, f"stderr={proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == main_sha
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", main_sha]


def test_push_head_to_main_from_another_branch_and_subdirectory(tmp_path: Path) -> None:
    """`git push origin HEAD:main` desde otra rama y desde un subdirectorio comprueba el SHA subido."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    _git_ok(local, "checkout", "-q", "-b", "change/subir-a-main")
    subdir = local / "backend" / "nested"
    subdir.mkdir(parents=True, exist_ok=True)
    head_sha = _commit_file(local, "backend/nested/file.txt", "hola\n", "feat: desde subdirectorio")

    proc = _git(subdir, "push", "origin", "HEAD:main", env=_push_env(log_path, exit_code=0))

    assert proc.returncode == 0, f"stderr={proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == head_sha
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", head_sha]


@pytest.mark.parametrize("branch_name", ["change/otra", "change/main-x"])
def test_push_non_main_branch_does_not_query_ci(tmp_path: Path, branch_name: str) -> None:
    """Subir otra rama (incluso si su nombre contiene `main`) no consulta `ci_verde.py`."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    _git_ok(local, "checkout", "-q", "-b", branch_name)
    branch_sha = _commit_file(local, "rama.txt", "contenido\n", "feat: cambio en rama")

    # exit_code=1 demostraría que si se llamase, bloquearía
    proc = _git(local, "push", "origin", branch_name, env=_push_env(log_path, exit_code=1))

    assert proc.returncode == 0, f"No debía consultar ni bloquear {branch_name}: {proc.stderr}"
    assert _remote_ref(remote, f"refs/heads/{branch_name}") == branch_sha
    assert _read_ci_calls(log_path) == []


def test_push_tag_named_main_does_not_query_ci(tmp_path: Path) -> None:
    """Una etiqueta llamada `main` (`refs/tags/main`) se ignora y no consulta."""
    local, remote, log_path, initial_sha = _setup_repos(tmp_path)
    _git_ok(local, "tag", "main")

    proc = _git(local, "push", "origin", "refs/tags/main", env=_push_env(log_path, exit_code=1))

    assert proc.returncode == 0, f"No debía bloquear la etiqueta main: {proc.stderr}"
    assert _remote_ref(remote, "refs/tags/main") == initial_sha
    assert _read_ci_calls(log_path) == []


def test_delete_remote_main_does_not_query_ci(tmp_path: Path) -> None:
    """Borrar `refs/heads/main` (SHA local todo ceros) se ignora y no consulta."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    _git_ok(remote, "config", "receive.denyDeleteCurrent", "ignore")

    proc = _git(local, "push", "origin", "--delete", "main", env=_push_env(log_path, exit_code=1))

    assert proc.returncode == 0, f"Borrar rama no debía consultar ni bloquear: {proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") is None
    assert _read_ci_calls(log_path) == []


def test_push_main_up_to_date_does_not_query_ci(tmp_path: Path) -> None:
    """Cuando no hay nada que subir (todo al día), sale con 0 sin consultar."""
    local, remote, log_path, initial_sha = _setup_repos(tmp_path)

    proc = _git(local, "push", "origin", "main", env=_push_env(log_path, exit_code=1))

    assert proc.returncode == 0, f"Todo al día no debía consultar ni bloquear: {proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == initial_sha
    assert _read_ci_calls(log_path) == []


def test_push_multiple_refs_with_red_main_blocks_all(tmp_path: Path) -> None:
    """Varias refs con `main` en rojo: falla y no cambia ninguna ref en el remoto."""
    local, remote, log_path, initial_sha = _setup_repos(tmp_path)
    _commit_file(local, "main_change.txt", "en main\n", "feat: cambio en main")
    _git_ok(local, "checkout", "-q", "-b", "change/otra")
    _commit_file(local, "otra_change.txt", "en otra\n", "feat: cambio en otra")

    proc = _git(
        local,
        "push",
        "origin",
        "change/otra",
        "main",
        env=_push_env(log_path, exit_code=1, stdout="Backend CI: rojo\n"),
    )

    assert proc.returncode != 0, f"Debía bloquear todo el push: {proc.stdout}\n{proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == initial_sha
    assert _remote_ref(remote, "refs/heads/change/otra") is None
    assert len(_read_ci_calls(log_path)) == 1


def test_push_multiple_refs_with_green_main_redirects_stdin(tmp_path: Path) -> None:
    """Al subir varias refs con `main` verde, `ci_verde.py` recibe stdin vacío (`</dev/null`)."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    main_sha = _commit_file(local, "main_change.txt", "en main\n", "feat: cambio en main")
    _git_ok(local, "checkout", "-q", "-b", "change/otra")
    other_sha = _commit_file(local, "otra_change.txt", "en otra\n", "feat: cambio en otra")

    proc = _git(
        local,
        "push",
        "origin",
        "main",
        "change/otra",
        env=_push_env(log_path, exit_code=0),
    )

    assert proc.returncode == 0, f"Debía permitir el push múltiple verde: {proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == main_sha
    assert _remote_ref(remote, "refs/heads/change/otra") == other_sha
    calls = _read_ci_calls(log_path)
    assert len(calls) == 1
    assert calls[0]["argv"] == ["--commit", main_sha]
    assert calls[0]["stdin"] == "", "ci_verde.py no debe consumir las demás líneas de stdin"


def test_push_main_with_no_verify_skips_hook_even_if_ci_red(tmp_path: Path) -> None:
    """`--no-verify` con CI en rojo sube `main` sin consultar `ci_verde.py`."""
    local, remote, log_path, _ = _setup_repos(tmp_path)
    new_sha = _commit_file(local, "emergencia.txt", "fix\n", "fix: emergencia")

    proc = _git(
        local,
        "push",
        "--no-verify",
        "origin",
        "main",
        env=_push_env(log_path, exit_code=1, stdout="Backend CI: rojo\n"),
    )

    assert proc.returncode == 0, f"--no-verify debía subir sin consultar: {proc.stderr}"
    assert _remote_ref(remote, "refs/heads/main") == new_sha
    assert _read_ci_calls(log_path) == []
