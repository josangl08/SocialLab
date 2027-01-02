"""Tests de cierre de los 5 huecos (WARNING 1-5) de la pasada 1 de verify.

Cubren:
- (1) `.github/workflows/e2e.yml` vigila `backend/assets/fonts/**` en `push` y `pull_request`.
- (2) `main` local por delante de `origin/main` aborta en `deploy.sh` antes de Docker.
- (3) Conexión rechazada (`curl` exit 7) justo tras `docker compose up -d` no aborta con error 7.
- (4) El aviso de backend parado existe y no se confunde con el mensaje final de despliegue.
- (5) Textos de `ci_verde.py` para `rojo`, `en curso` y `cancelado`/`omitido`, y su propagación
      a la salida de `deploy/deploy.sh`.

No llaman a GitHub, Docker, SSH, VPS ni a la base de datos real.
"""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
import os
from pathlib import Path, PurePosixPath
import runpy
import shutil
import stat
import subprocess
import sys
from typing import Any
import urllib.request

import pytest
import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
DEPLOY_SH = REPO_ROOT / "deploy" / "deploy.sh"
CI_VERDE_SCRIPT = REPO_ROOT / ".github" / "scripts" / "ci_verde.py"

SIMPLE_BACKEND_WORKFLOW = """name: Backend CI
on:
  push:
    branches: ["main", "change/**"]
    paths:
      - "backend/**"
      - "deploy/**"
      - ".github/workflows/**"
  pull_request:
    branches: ["main"]
    paths:
      - "backend/**"
      - "deploy/**"
      - ".github/workflows/**"
"""


# ---------------------------------------------------------------------------
# Helpers generales (YAML / git / ejecutables falsos)
# ---------------------------------------------------------------------------


def _load_workflow(name: str) -> dict[Any, Any]:
    path = WORKFLOWS_DIR / name
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{name} debe parsearse como diccionario YAML"
    return data


def _get_event_paths(workflow: dict[Any, Any], name: str, event: str) -> list[str]:
    on_section = workflow.get("on") if "on" in workflow else workflow.get(True)
    assert isinstance(on_section, dict), f"{name} debe definir la sección `on:`"
    event_cfg = on_section.get(event)
    assert isinstance(event_cfg, dict), f"{name} debe definir `on.{event}`"
    paths = event_cfg.get("paths")
    assert isinstance(paths, list) and paths, f"{name} debe definir `on.{event}.paths` no vacío"
    assert all(isinstance(p, str) for p in paths), f"{name}: todas las rutas deben ser cadenas"
    return paths


def _path_matches_github_glob(rel_path: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        prefix = pattern[:-3].rstrip("/")
        return rel_path == prefix or rel_path.startswith(prefix + "/")
    if "*" not in pattern and "?" not in pattern and "[" not in pattern:
        return rel_path == pattern
    return PurePosixPath(rel_path).match(pattern)


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ---------------------------------------------------------------------------
# Helpers para `ci_verde.py` en memoria
# ---------------------------------------------------------------------------


@dataclass
class _FakeHTTPResponse:
    body: bytes
    status: int = 200

    def read(self) -> bytes:
        return self.body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


@dataclass
class _CiVerdeResult:
    rc: int
    stdout: str
    stderr: str

    @property
    def combined(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


def _make_run(
    *,
    head_sha: str,
    status: str = "completed",
    conclusion: str | None = "success",
    run_started_at: str = "2027-01-02T12:00:00Z",
    head_branch: str = "main",
) -> dict[str, Any]:
    return {
        "head_sha": head_sha,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": run_started_at,
        "head_branch": head_branch,
    }


def _run_ci_verde(
    monkeypatch: pytest.MonkeyPatch,
    repo: Path,
    argv: list[str],
    runs: list[dict[str, Any]],
) -> _CiVerdeResult:
    payload = json.dumps({"workflow_runs": runs}).encode("utf-8")

    def fake_urlopen(_req: Any, timeout: Any = None) -> _FakeHTTPResponse:
        return _FakeHTTPResponse(body=payload, status=200)

    monkeypatch.chdir(repo)
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(sys, "argv", [str(CI_VERDE_SCRIPT), *argv])

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out_buf)
    monkeypatch.setattr(sys, "stderr", err_buf)

    rc = 0
    try:
        runpy.run_path(str(CI_VERDE_SCRIPT), run_name="__main__")
    except SystemExit as exc:
        if exc.code is None:
            rc = 0
        elif isinstance(exc.code, int):
            rc = exc.code
        else:
            err_buf.write(str(exc.code))
            rc = 1

    return _CiVerdeResult(rc=rc, stdout=out_buf.getvalue(), stderr=err_buf.getvalue())


def _init_ci_repo(tmp_path: Path) -> tuple[Path, str]:
    repo = tmp_path / "ci_repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "checkout", "-b", "main")
    _git(repo, "config", "user.name", "SocialLab Test")
    _git(repo, "config", "user.email", "test@sociallab.local")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "remote", "add", "origin", "https://github.com/acme/sociallab.git")

    wf = repo / ".github" / "workflows" / "backend-ci.yml"
    wf.parent.mkdir(parents=True, exist_ok=True)
    wf.write_text(SIMPLE_BACKEND_WORKFLOW, encoding="utf-8")
    (repo / "backend").mkdir(exist_ok=True)
    (repo / "backend" / "app.py").write_text("x = 1\n", encoding="utf-8")

    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "commit inicial")
    return repo, _git(repo, "rev-parse", "HEAD")


# ---------------------------------------------------------------------------
# Helpers para `deploy/deploy.sh` en sandbox git temporal
# ---------------------------------------------------------------------------


FAKE_DOCKER_SOURCE = """#!/usr/bin/env bash
set -euo pipefail

log_file="$FAKE_LOG"

if [ "${1:-}" = "compose" ]; then
  shift
  sub="${1:-}"
  shift || true
  case "$sub" in
    build)
      echo "docker:build|$*" >> "$log_file"
      exit "${FAKE_BUILD_RC:-0}"
      ;;
    ps)
      echo "docker:ps|$*" >> "$log_file"
      state="${FAKE_BACKEND_STATE:-running}"
      if [ "$state" = "running" ]; then
        echo "backend"
      fi
      exit 0
      ;;
    exec)
      cat > /dev/null
      echo "docker:exec|$*" >> "$log_file"
      exit "${FAKE_EXEC_RC:-0}"
      ;;
    up)
      echo "docker:up|$*" >> "$log_file"
      exit "${FAKE_UP_RC:-0}"
      ;;
    logs)
      echo "docker:logs|$*" >> "$log_file"
      echo "FAKE_BACKEND_LOG_LINE"
      exit 0
      ;;
    *)
      echo "docker:compose:$sub|$*" >> "$log_file"
      exit 0
      ;;
  esac
elif [ "${1:-}" = "image" ] && [ "${2:-}" = "prune" ]; then
  echo "docker:prune|$*" >> "$log_file"
  exit 0
else
  echo "docker:other|$*" >> "$log_file"
  exit 0
fi
"""

FAKE_CURL_SOURCE = """#!/usr/bin/env python3
import json
import os
import sys

log_path = os.environ["FAKE_LOG"]
plan_path = os.environ["FAKE_CURL_PLAN"]
idx_path = os.environ["FAKE_CURL_IDX"]

url = next((a for a in sys.argv[1:] if a.startswith("http://") or a.startswith("https://")), "")
with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(f"curl|{url}\\n")

with open(plan_path, "r", encoding="utf-8") as fh:
    seq = json.load(fh)

idx = 0
if os.path.exists(idx_path):
    with open(idx_path, "r", encoding="utf-8") as fh:
        idx = int(fh.read().strip() or "0")

entry = seq[min(idx, len(seq) - 1)]
with open(idx_path, "w", encoding="utf-8") as fh:
    fh.write(str(idx + 1))

if entry.get("stderr"):
    sys.stderr.write(str(entry["stderr"]) + "\\n")
if entry.get("body"):
    sys.stdout.write(str(entry["body"]))
sys.exit(int(entry.get("exit_code", 0)))
"""

FAKE_SLEEP_SOURCE = """#!/usr/bin/env bash
echo "sleep|${1:-0}" >> "$FAKE_LOG"
exit 0
"""

FAKE_CI_VERDE_STUB = """#!/usr/bin/env python3
import os
import sys

with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as fh:
    fh.write("ci_verde|" + " ".join(sys.argv[1:]) + "\\n")

out = os.environ.get("FAKE_CI_STDOUT", "")
if out:
    sys.stdout.write(out + "\\n")
sys.exit(int(os.environ.get("FAKE_CI_RC", "0")))
"""

SITECUSTOMIZE_MOCK_GITHUB = """import os
import subprocess
import urllib.request


class _MockResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return 200

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None


def _mock_urlopen(_req, timeout=None):
    runs_path = os.environ["MOCK_GITHUB_RUNS_JSON"]
    with open(runs_path, "rb") as fh:
        return _MockResponse(fh.read())


_real_subprocess_run = subprocess.run


def _mock_subprocess_run(cmd, *args, **kwargs):
    if list(cmd) == ["git", "remote", "get-url", "origin"]:
        return subprocess.CompletedProcess(
            args=cmd,
            returncode=0,
            stdout="https://github.com/acme/sociallab.git\\n",
            stderr="",
        )
    return _real_subprocess_run(cmd, *args, **kwargs)


if os.environ.get("MOCK_GITHUB_RUNS_JSON"):
    urllib.request.urlopen = _mock_urlopen
    subprocess.run = _mock_subprocess_run
"""


@dataclass
class _DeployEnv:
    repo: Path
    origin: Path
    fake_bin: Path
    log_file: Path
    curl_plan_file: Path
    curl_idx_file: Path
    mock_py_dir: Path
    mock_runs_file: Path
    commit_old: str
    commit_new: str

    def events(self) -> list[str]:
        if not self.log_file.exists():
            return []
        return [
            line.strip()
            for line in self.log_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def event_kinds(self) -> list[str]:
        return [ev.split("|", 1)[0] for ev in self.events()]

    def run_deploy(
        self,
        *,
        backend_state: str = "running",
        curl_seq: list[dict[str, Any]] | None = None,
        ci_rc: int = 0,
        ci_stdout: str = "backend-ci.yml: verde abc1234 main",
        github_runs: list[dict[str, Any]] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        for path in (self.log_file, self.curl_idx_file):
            if path.exists():
                path.unlink()

        plan = curl_seq or [{"exit_code": 0, "body": '{"status":"running"}'}]
        self.curl_plan_file.write_text(json.dumps(plan), encoding="utf-8")

        env = os.environ.copy()
        env["PATH"] = f"{self.fake_bin}{os.pathsep}{env.get('PATH', '/usr/bin:/bin')}"
        env["FAKE_LOG"] = str(self.log_file)
        env["FAKE_CURL_PLAN"] = str(self.curl_plan_file)
        env["FAKE_CURL_IDX"] = str(self.curl_idx_file)
        env["FAKE_BACKEND_STATE"] = backend_state
        env["FAKE_CI_RC"] = str(ci_rc)
        env["FAKE_CI_STDOUT"] = ci_stdout

        if github_runs is not None:
            self.mock_runs_file.write_text(
                json.dumps({"workflow_runs": github_runs}), encoding="utf-8"
            )
            env["MOCK_GITHUB_RUNS_JSON"] = str(self.mock_runs_file)
            prev_pp = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                f"{self.mock_py_dir}{os.pathsep}{prev_pp}" if prev_pp else str(self.mock_py_dir)
            )
        else:
            env.pop("MOCK_GITHUB_RUNS_JSON", None)

        return subprocess.run(
            ["bash", str(self.repo / "deploy" / "deploy.sh")],
            cwd=str(self.repo),
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )


def _build_deploy_env(tmp_path: Path, *, use_real_ci_verde: bool = False) -> _DeployEnv:
    origin = tmp_path / "origin.git"
    pusher = tmp_path / "pusher"
    repo = tmp_path / "vps"
    fake_bin = tmp_path / "fake_bin"
    mock_py_dir = tmp_path / "mock_py"

    origin.mkdir(parents=True)
    _git(origin, "init", "--bare", "-b", "main")

    _git(tmp_path, "clone", str(origin), str(pusher))
    _git(pusher, "config", "user.name", "SocialLab Test")
    _git(pusher, "config", "user.email", "test@sociallab.local")
    _git(pusher, "config", "commit.gpgsign", "false")

    (pusher / "deploy").mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEPLOY_SH, pusher / "deploy" / "deploy.sh")
    (pusher / "deploy" / "publicaciones_proximas.py").write_text("raise SystemExit(0)\n")

    wf = pusher / ".github" / "workflows" / "backend-ci.yml"
    wf.parent.mkdir(parents=True, exist_ok=True)
    wf.write_text(SIMPLE_BACKEND_WORKFLOW, encoding="utf-8")

    ci_dest = pusher / ".github" / "scripts" / "ci_verde.py"
    if use_real_ci_verde:
        ci_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(CI_VERDE_SCRIPT, ci_dest)
    else:
        _write_executable(ci_dest, FAKE_CI_VERDE_STUB)

    (pusher / "backend").mkdir(exist_ok=True)
    (pusher / "backend" / "app.py").write_text("v = 1\n", encoding="utf-8")

    _git(pusher, "add", "-A")
    _git(pusher, "commit", "-m", "v1")
    _git(pusher, "branch", "-M", "main")
    _git(pusher, "push", "-u", "origin", "main")
    commit_old = _git(pusher, "rev-parse", "HEAD")

    _git(tmp_path, "clone", str(origin), str(repo))
    _git(repo, "config", "user.name", "SocialLab VPS")
    _git(repo, "config", "user.email", "vps@sociallab.local")
    _git(repo, "config", "commit.gpgsign", "false")

    (pusher / "backend" / "app.py").write_text("v = 2\n", encoding="utf-8")
    _git(pusher, "add", "backend/app.py")
    _git(pusher, "commit", "-m", "v2")
    _git(pusher, "push", "origin", "main")
    commit_new = _git(pusher, "rev-parse", "HEAD")

    _write_executable(fake_bin / "docker", FAKE_DOCKER_SOURCE)
    _write_executable(fake_bin / "curl", FAKE_CURL_SOURCE)
    _write_executable(fake_bin / "sleep", FAKE_SLEEP_SOURCE)

    mock_py_dir.mkdir(parents=True, exist_ok=True)
    (mock_py_dir / "sitecustomize.py").write_text(SITECUSTOMIZE_MOCK_GITHUB, encoding="utf-8")

    return _DeployEnv(
        repo=repo,
        origin=origin,
        fake_bin=fake_bin,
        log_file=tmp_path / "events.log",
        curl_plan_file=tmp_path / "curl_plan.json",
        curl_idx_file=tmp_path / "curl_idx.txt",
        mock_py_dir=mock_py_dir,
        mock_runs_file=tmp_path / "github_runs.json",
        commit_old=commit_old,
        commit_new=commit_new,
    )


# ---------------------------------------------------------------------------
# WARNING 1: e2e.yml vigila backend/assets/fonts/** en push y pull_request
# ---------------------------------------------------------------------------


class TestE2eFontsPathFilter:
    """WARNING 1: `e2e.yml` debe dispararse si cambia `backend/assets/fonts/**`."""

    @pytest.mark.parametrize("event", ("push", "pull_request"))
    def test_e2e_triggers_on_backend_assets_fonts(self, event: str) -> None:
        workflow = _load_workflow("e2e.yml")
        paths = _get_event_paths(workflow, "e2e.yml", event)

        assert "backend/assets/fonts/**" in paths, (
            f"e2e.yml (`on.{event}.paths`) debe incluir `backend/assets/fonts/**`"
        )
        assert any(
            _path_matches_github_glob("backend/assets/fonts/Inter-Regular.ttf", p) for p in paths
        )


# ---------------------------------------------------------------------------
# WARNING 2: main local por delante de origin/main aborta antes de docker
# ---------------------------------------------------------------------------


class TestDeployLocalMainAhead:
    """WARNING 2: `main` local por delante de `origin/main` debe abortar antes de Docker."""

    def test_local_main_ahead_of_origin_aborts_before_docker(self, tmp_path: Path) -> None:
        env = _build_deploy_env(tmp_path)

        # Adelantamos `main` local al commit de origin y añadimos un commit extra SOLO local.
        _git(env.repo, "fetch", "origin")
        _git(env.repo, "merge", "--ff-only", "origin/main")
        (env.repo / "local_ahead.txt").write_text("commit solo en el VPS\n", encoding="utf-8")
        _git(env.repo, "add", "local_ahead.txt")
        _git(env.repo, "commit", "-m", "commit local por delante de origin/main")
        local_ahead_sha = _git(env.repo, "rev-parse", "HEAD")

        # Confirmamos que es estrictamente por delante (origin/main es ancestro de HEAD),
        # caso donde `git merge --ff-only origin/main` sale con 0 sin hacer nada.
        is_ancestor = subprocess.run(
            ["git", "merge-base", "--is-ancestor", "origin/main", "HEAD"],
            cwd=str(env.repo),
            check=False,
        )
        assert is_ancestor.returncode == 0
        assert local_ahead_sha != env.commit_new

        res = env.run_deploy()

        assert res.returncode != 0, (
            "deploy.sh debe abortar cuando main local está por delante de origin/main"
        )
        assert _git(env.repo, "rev-parse", "HEAD") == local_ahead_sha
        kinds = env.event_kinds()
        assert not any(k.startswith("docker:") for k in kinds), (
            f"No debe ejecutarse ningún comando Docker si main local está por delante: {kinds}"
        )
        assert "curl" not in kinds


# ---------------------------------------------------------------------------
# WARNING 3: conexión rechazada (curl exit 7) justo tras up -d no aborta con 7
# ---------------------------------------------------------------------------


class TestDeployCurlConnectionRefused:
    """WARNING 3: `curl` con exit 7 recién levantado el contenedor debe reintentarse."""

    def test_connection_refused_after_up_retries_and_succeeds(self, tmp_path: Path) -> None:
        env = _build_deploy_env(tmp_path)

        res = env.run_deploy(
            curl_seq=[
                {"exit_code": 7, "stderr": "curl: (7) Failed to connect to 127.0.0.1 port 8000"},
                {"exit_code": 7, "stderr": "curl: (7) Failed to connect to 127.0.0.1 port 8000"},
                {"exit_code": 7, "stderr": "curl: (7) Failed to connect to 127.0.0.1 port 8000"},
                {"exit_code": 0, "body": '{"status":"not_running"}'},
                {"exit_code": 0, "body": '{"status":"running"}'},
            ]
        )

        assert res.returncode == 0, (
            f"Conexión rechazada (exit 7) tras up -d no debe abortar: "
            f"rc={res.returncode}, stderr={res.stderr}"
        )
        kinds = env.event_kinds()
        assert kinds.count("curl") == 5
        assert kinds.count("sleep") >= 4
        assert "docker:up" in kinds
        assert "docker:prune" in kinds

    def test_persistent_connection_refused_exhausts_retries_instead_of_exit_7(
        self, tmp_path: Path
    ) -> None:
        env = _build_deploy_env(tmp_path)

        res = env.run_deploy(
            curl_seq=[
                {"exit_code": 7, "stderr": "curl: (7) Failed to connect to 127.0.0.1 port 8000"}
            ]
        )

        assert res.returncode == 1, (
            f"Con exit 7 persistente debe agotar reintentos y fallar con 1, no con {res.returncode}"
        )
        kinds = env.event_kinds()
        assert kinds.count("curl") == 36
        assert "docker:logs" in kinds
        assert "docker:prune" not in kinds


# ---------------------------------------------------------------------------
# WARNING 4: el aviso de backend parado existe, sin bastar el mensaje final
# ---------------------------------------------------------------------------


def _is_stopped_backend_notice_line(line: str) -> bool:
    low = line.lower()
    if "despliegue correcto" in low:
        return False
    mentions_publications = "publicaci" in low
    mentions_stopped = any(tok in low for tok in ("no está en marcha", "parado", "detenido"))
    return mentions_publications and mentions_stopped


class TestDeployBackendStoppedNotice:
    """WARNING 4: el aviso de backend parado debe existir independientemente del mensaje final."""

    def test_backend_stopped_emits_explicit_notice_distinct_from_final_message(
        self, tmp_path: Path
    ) -> None:
        env_stopped = _build_deploy_env(tmp_path / "stopped")
        res_stopped = env_stopped.run_deploy(backend_state="stopped")

        assert res_stopped.returncode == 0, (
            f"stdout={res_stopped.stdout}\nstderr={res_stopped.stderr}"
        )
        kinds = env_stopped.event_kinds()
        assert "docker:ps" in kinds
        assert "docker:exec" not in kinds
        assert "docker:up" in kinds
        assert "docker:prune" in kinds

        stopped_lines = f"{res_stopped.stdout}\n{res_stopped.stderr}".splitlines()
        notice_lines = [line for line in stopped_lines if _is_stopped_backend_notice_line(line)]
        assert notice_lines, (
            "Falta una línea de aviso explícita indicando que el backend no está en marcha "
            "y no se comprueban las publicaciones (distinta del mensaje final de despliegue).\n"
            f"Salida obtenida:\n{res_stopped.stdout}\n{res_stopped.stderr}"
        )

        # Control: con el backend en marcha NO debe aparecer ese aviso.
        env_running = _build_deploy_env(tmp_path / "running")
        res_running = env_running.run_deploy(backend_state="running")
        assert res_running.returncode == 0
        running_lines = f"{res_running.stdout}\n{res_running.stderr}".splitlines()
        false_positives = [line for line in running_lines if _is_stopped_backend_notice_line(line)]
        assert not false_positives, (
            f"El aviso de backend parado no debe aparecer cuando el backend está en marcha: "
            f"{false_positives}"
        )


# ---------------------------------------------------------------------------
# WARNING 5: textos de ci_verde (rojo, en curso, cancelado) y salida de deploy.sh
# ---------------------------------------------------------------------------


class TestCiVerdeStatusTextsAndDeployPropagation:
    """WARNING 5: `ci_verde.py` dice cuál de los casos es y `deploy.sh` lo muestra."""

    @pytest.mark.parametrize(
        ("status", "conclusion", "expected_token", "forbidden_tokens"),
        [
            (
                "completed",
                "failure",
                "rojo",
                ("en curso", "cancelado", "omitido", "sin ejecución", "verde"),
            ),
            (
                "in_progress",
                None,
                "en curso",
                ("rojo", "cancelado", "omitido", "sin ejecución", "verde"),
            ),
            (
                "completed",
                "cancelled",
                "cancelado",
                ("rojo", "en curso", "sin ejecución", "verde"),
            ),
            (
                "completed",
                "skipped",
                "omitido",
                ("rojo", "en curso", "sin ejecución", "verde"),
            ),
        ],
    )
    def test_ci_verde_reports_exact_reason_text(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        status: str,
        conclusion: str | None,
        expected_token: str,
        forbidden_tokens: tuple[str, ...],
    ) -> None:
        repo, sha = _init_ci_repo(tmp_path)
        runs = [_make_run(head_sha=sha, status=status, conclusion=conclusion, head_branch="main")]

        res = _run_ci_verde(monkeypatch, repo, ["backend-ci.yml"], runs)

        assert res.rc == 1
        out_lower = res.combined.lower()
        assert "backend-ci.yml" in out_lower
        assert sha[:7] in res.combined
        assert expected_token in out_lower, (
            f"La salida de ci_verde debe mencionar {expected_token!r}; salida: {res.combined!r}"
        )
        for forbidden in forbidden_tokens:
            assert forbidden not in out_lower, (
                f"La salida no debe mezclar el estado {forbidden!r}; salida: {res.combined!r}"
            )

    @pytest.mark.parametrize(
        ("status", "conclusion", "expected_token"),
        [
            ("completed", "failure", "rojo"),
            ("in_progress", None, "en curso"),
            ("completed", "cancelled", "cancelado"),
        ],
    )
    def test_deploy_propagates_ci_verde_reason_to_output(
        self,
        tmp_path: Path,
        status: str,
        conclusion: str | None,
        expected_token: str,
    ) -> None:
        env = _build_deploy_env(tmp_path, use_real_ci_verde=True)
        runs = [
            _make_run(
                head_sha=env.commit_new,
                status=status,
                conclusion=conclusion,
                head_branch="main",
            )
        ]

        res = env.run_deploy(github_runs=runs)

        assert res.returncode != 0
        assert _git(env.repo, "rev-parse", "HEAD") == env.commit_old
        assert not any(k.startswith("docker:") for k in env.event_kinds())

        combined = f"{res.stdout}\n{res.stderr}"
        combined_lower = combined.lower()
        assert "backend-ci.yml" in combined_lower
        assert env.commit_new[:7] in combined
        assert expected_token in combined_lower, (
            f"deploy.sh debe propagar el motivo {expected_token!r} de ci_verde.py a su salida; "
            f"salida: {combined!r}"
        )
