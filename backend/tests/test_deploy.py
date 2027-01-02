"""Tests desde spec.md y design.md (D3 y D4) para despliegue en producción.

Cubren:
- openspec/changes/puerta-ci-y-deploy/specs/operacion-produccion/spec.md
  (Desplegar solo código comprobado, No cortar publicaciones,
   Despliegue confirmado con el planificador)
- openspec/changes/puerta-ci-y-deploy/design.md (D3 y D4)

Cómo se prueban:
- `deploy/deploy.sh` real en un repositorio git temporal con `docker`, `curl`,
  `sleep` y `.github/scripts/ci_verde.py` falsos. Nunca llama a Docker, SSH ni red.
- `deploy/publicaciones_proximas.py` ejecutado con `runpy.run_path` y
  `FakeSupabase` en `database.supabase_client._supabase_admin_client`.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import sys
from typing import Any

import pytest

import database.supabase_client as supabase_client_module
from tests.fake_supabase import FakeSupabase

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
DEPLOY_SH = REPO_ROOT / "deploy" / "deploy.sh"
PUBLICACIONES_SCRIPT = REPO_ROOT / "deploy" / "publicaciones_proximas.py"


# ---------------------------------------------------------------------------
# Helpers para `deploy/publicaciones_proximas.py` (D3)
# ---------------------------------------------------------------------------


@dataclass
class ScriptResult:
    rc: int
    stdout: str
    stderr: str
    exception: BaseException | None = None

    @property
    def output(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


def _run_publicaciones_script(
    monkeypatch: pytest.MonkeyPatch,
    fake_db: Any,
    *,
    catch_exception: bool = False,
) -> ScriptResult:
    """Ejecuta `deploy/publicaciones_proximas.py` con el cliente admin sustituido."""
    assert PUBLICACIONES_SCRIPT.is_file(), f"No existe {PUBLICACIONES_SCRIPT}"

    monkeypatch.setattr(supabase_client_module, "_supabase_admin_client", fake_db)
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out_buf)
    monkeypatch.setattr(sys, "stderr", err_buf)

    rc = 0
    caught: BaseException | None = None
    try:
        runpy.run_path(str(PUBLICACIONES_SCRIPT), run_name="__main__")
    except SystemExit as exc:
        if exc.code is None:
            rc = 0
        elif isinstance(exc.code, int):
            rc = exc.code
        else:
            err_buf.write(str(exc.code))
            rc = 1
    except Exception as exc:
        if not catch_exception:
            raise
        caught = exc
        rc = 1

    return ScriptResult(
        rc=rc,
        stdout=out_buf.getvalue(),
        stderr=err_buf.getvalue(),
        exception=caught,
    )


def _job_row(
    post_id: str,
    status: str,
    delta: timedelta,
    *,
    job_id: str | None = None,
) -> dict[str, Any]:
    scheduled_time = (datetime.now(timezone.utc) + delta).isoformat()
    return {
        "id": f"row-{post_id}",
        "job_id": job_id or f"publish_post_{post_id}",
        "job_type": "publish_post",
        "post_id": post_id,
        "status": status,
        "scheduled_time": scheduled_time,
        "retry_count": 0,
        "max_retries": 3,
    }


class _FailingSupabase:
    """Doble de Supabase que falla al consultar `scheduled_jobs`."""

    def table(self, _name: str) -> Any:
        raise RuntimeError("Supabase no disponible (timeout simulado)")


# ---------------------------------------------------------------------------
# Helpers para `deploy/deploy.sh` (D4)
# ---------------------------------------------------------------------------


FAKE_CI_VERDE_SOURCE = """#!/usr/bin/env python3
import os
import subprocess
import sys

log_path = os.environ["FAKE_LOG"]
args = sys.argv[1:]

resolved_commit = ""
if "--commit" in args:
    idx = args.index("--commit")
    if idx + 1 < len(args):
        ref = args[idx + 1]
        res = subprocess.run(
            ["git", "rev-parse", ref],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            resolved_commit = res.stdout.strip()

with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(f"ci_verde|{' '.join(args)}|resolved={resolved_commit}\\n")

if os.environ.get("FAKE_ADVANCE_MAIN_ON_CI_VERDE") == "1":
    pusher_dir = os.environ["FAKE_PUSHER_DIR"]
    with open(os.path.join(pusher_dir, "app.txt"), "w", encoding="utf-8") as fh:
        fh.write("v3-sneaky\\n")
    subprocess.run(["git", "-C", pusher_dir, "add", "app.txt"], check=True)
    subprocess.run(
        ["git", "-C", pusher_dir, "commit", "-m", "commit durante el despliegue"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        ["git", "-C", pusher_dir, "push", "origin", "main"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

stdout_msg = os.environ.get("FAKE_CI_STDOUT", "")
stderr_msg = os.environ.get("FAKE_CI_STDERR", "")
if stdout_msg:
    sys.stdout.write(stdout_msg + "\\n")
if stderr_msg:
    sys.stderr.write(stderr_msg + "\\n")
sys.exit(int(os.environ.get("FAKE_CI_RC", "0")))
"""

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
      if [ "$state" = "error" ]; then
        echo "Cannot connect to the Docker daemon" >&2
        exit 1
      fi
      if [ "$state" = "running" ]; then
        case " $* " in
          *" --services "*)
            echo "backend"
            ;;
          *" -q "*|*" --quiet "*)
            echo "deadbeef1234"
            ;;
          *)
            printf "NAME\\tSERVICE\\tSTATUS\\nbackend\\tbackend\\tUp 5 minutes\\n"
            ;;
        esac
      fi
      exit 0
      ;;
    exec)
      stdin_file="${FAKE_EXEC_STDIN_FILE:-/dev/null}"
      cat > "$stdin_file"
      echo "docker:exec|$*" >> "$log_file"
      if [ -n "${FAKE_EXEC_OUT:-}" ]; then
        printf "%s\\n" "$FAKE_EXEC_OUT"
      fi
      exit "${FAKE_EXEC_RC:-0}"
      ;;
    up)
      echo "docker:up|$*" >> "$log_file"
      exit "${FAKE_UP_RC:-0}"
      ;;
    logs)
      echo "docker:logs|$*" >> "$log_file"
      echo "${FAKE_LOGS_OUT:-FAKE_BACKEND_LOG_LINE_42}"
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

args = sys.argv[1:]
fail_on_http = False
write_out = None
out_file = None
url = ""

i = 0
while i < len(args):
    a = args[i]
    if a in ("-f", "--fail"):
        fail_on_http = True
    elif a.startswith("-") and not a.startswith("--") and "f" in a[1:]:
        fail_on_http = True
    elif a in ("-w", "--write-out") and i + 1 < len(args):
        write_out = args[i + 1]
        i += 1
    elif a in ("-o", "--output") and i + 1 < len(args):
        out_file = args[i + 1]
        i += 1
    elif a in ("--max-time", "-m", "-H", "--header", "-X", "--request") and i + 1 < len(args):
        i += 1
    elif a.startswith("http://") or a.startswith("https://"):
        url = a
    i += 1

with open(log_path, "a", encoding="utf-8") as fh:
    fh.write(f"curl|{url}\\n")

with open(plan_path, "r", encoding="utf-8") as fh:
    plan = json.load(fh)

if "/health/scheduler" not in url and url.endswith("/health"):
    entry = plan.get("health", {"http_code": 200, "body": '{"status":"ok"}'})
else:
    seq = plan.get("scheduler", [{"http_code": 200, "body": '{"status":"running"}'}])
    idx = 0
    if os.path.exists(idx_path):
        with open(idx_path, "r", encoding="utf-8") as fh:
            idx = int(fh.read().strip() or "0")
    entry = seq[min(idx, len(seq) - 1)]
    with open(idx_path, "w", encoding="utf-8") as fh:
        fh.write(str(idx + 1))

if entry.get("exit_code") is not None:
    if write_out is not None:
        sys.stdout.write(write_out.replace("\\\\n", "\\n").replace("%{http_code}", "000"))
    sys.exit(int(entry["exit_code"]))

http_code = int(entry.get("http_code", 200))
body = str(entry.get("body", ""))

if out_file is not None:
    with open(out_file, "w", encoding="utf-8") as fh:
        fh.write(body)
elif not (fail_on_http and http_code >= 400):
    sys.stdout.write(body)

if write_out is not None:
    rendered = write_out.replace("\\\\n", "\\n").replace("%{http_code}", str(http_code))
    sys.stdout.write(rendered)

if fail_on_http and http_code >= 400:
    sys.exit(22)
sys.exit(0)
"""

FAKE_SLEEP_SOURCE = """#!/usr/bin/env bash
echo "sleep|${1:-0}" >> "$FAKE_LOG"
exit 0
"""


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return res.stdout.strip()


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


@dataclass
class DeploySandbox:
    repo: Path
    pusher: Path
    origin: Path
    fake_bin: Path
    log_file: Path
    exec_stdin_file: Path
    curl_plan_file: Path
    curl_idx_file: Path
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

    def total_sleep_seconds(self) -> float:
        total = 0.0
        for ev in self.events():
            if ev.startswith("sleep|"):
                total += float(ev.split("|", 1)[1])
        return total

    def head_sha(self) -> str:
        return _git(self.repo, "rev-parse", "HEAD")

    def origin_main_sha(self) -> str:
        return _git(self.origin, "rev-parse", "refs/heads/main")

    def run_deploy(
        self,
        *,
        ci_rc: int = 0,
        ci_stdout: str = "backend-ci.yml: verde (abc1234 main)",
        ci_stderr: str = "",
        advance_main_on_ci: bool = False,
        build_rc: int = 0,
        backend_state: str = "running",
        exec_rc: int = 0,
        exec_out: str = "",
        up_rc: int = 0,
        curl_plan: dict[str, Any] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if self.log_file.exists():
            self.log_file.unlink()
        if self.curl_idx_file.exists():
            self.curl_idx_file.unlink()
        if self.exec_stdin_file.exists():
            self.exec_stdin_file.unlink()

        plan = curl_plan or {
            "health": {"http_code": 200, "body": '{"status":"ok"}'},
            "scheduler": [{"http_code": 200, "body": '{"status":"running"}'}],
        }
        self.curl_plan_file.write_text(json.dumps(plan), encoding="utf-8")

        env = os.environ.copy()
        env["PATH"] = f"{self.fake_bin}{os.pathsep}{env.get('PATH', '/usr/bin:/bin')}"
        env["FAKE_LOG"] = str(self.log_file)
        env["FAKE_EXEC_STDIN_FILE"] = str(self.exec_stdin_file)
        env["FAKE_CURL_PLAN"] = str(self.curl_plan_file)
        env["FAKE_CURL_IDX"] = str(self.curl_idx_file)
        env["FAKE_PUSHER_DIR"] = str(self.pusher)
        env["FAKE_CI_RC"] = str(ci_rc)
        env["FAKE_CI_STDOUT"] = ci_stdout
        env["FAKE_CI_STDERR"] = ci_stderr
        env["FAKE_ADVANCE_MAIN_ON_CI_VERDE"] = "1" if advance_main_on_ci else "0"
        env["FAKE_BUILD_RC"] = str(build_rc)
        env["FAKE_BACKEND_STATE"] = backend_state
        env["FAKE_EXEC_RC"] = str(exec_rc)
        env["FAKE_EXEC_OUT"] = exec_out
        env["FAKE_UP_RC"] = str(up_rc)

        return subprocess.run(
            ["bash", str(self.repo / "deploy" / "deploy.sh")],
            cwd=str(self.repo),
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )


@pytest.fixture
def deploy_sandbox(tmp_path: Path) -> DeploySandbox:
    """Crea origin bare + clon del VPS en commit_old + commit_new en origin/main."""
    assert DEPLOY_SH.is_file(), f"No existe {DEPLOY_SH}"

    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "main")

    repo = tmp_path / "vps_repo"
    _git(tmp_path, "clone", str(origin), str(repo))
    _git(repo, "config", "user.email", "test@sociallab.local")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "checkout", "-b", "main")

    (repo / "deploy").mkdir(parents=True, exist_ok=True)
    shutil.copy2(DEPLOY_SH, repo / "deploy" / "deploy.sh")
    (repo / "deploy" / "publicaciones_proximas.py").write_text(
        "# stub publicaciones_proximas\n", encoding="utf-8"
    )
    _write_executable(repo / ".github" / "scripts" / "ci_verde.py", FAKE_CI_VERDE_SOURCE)
    (repo / "app.txt").write_text("v1\n", encoding="utf-8")

    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "commit inicial")
    _git(repo, "push", "-u", "origin", "main")
    commit_old = _git(repo, "rev-parse", "HEAD")

    pusher = tmp_path / "pusher"
    _git(tmp_path, "clone", str(origin), str(pusher))
    _git(pusher, "config", "user.email", "test@sociallab.local")
    _git(pusher, "config", "user.name", "Test")
    (pusher / "app.txt").write_text("v2\n", encoding="utf-8")
    _git(pusher, "add", "app.txt")
    _git(pusher, "commit", "-m", "nuevo commit en main")
    _git(pusher, "push", "origin", "main")
    commit_new = _git(pusher, "rev-parse", "HEAD")

    fake_bin = tmp_path / "fake_bin"
    _write_executable(fake_bin / "docker", FAKE_DOCKER_SOURCE)
    _write_executable(fake_bin / "curl", FAKE_CURL_SOURCE)
    _write_executable(fake_bin / "sleep", FAKE_SLEEP_SOURCE)

    return DeploySandbox(
        repo=repo,
        pusher=pusher,
        origin=origin,
        fake_bin=fake_bin,
        log_file=tmp_path / "events.log",
        exec_stdin_file=tmp_path / "exec_stdin.txt",
        curl_plan_file=tmp_path / "curl_plan.json",
        curl_idx_file=tmp_path / "curl_idx.txt",
        commit_old=commit_old,
        commit_new=commit_new,
    )


# ===========================================================================
# Tests de `deploy/publicaciones_proximas.py` (D3 + spec «No cortar publicaciones»)
# ===========================================================================


class TestPublicacionesProximas:
    def test_empty_table_allows_deploy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        fake_db = FakeSupabase({"scheduled_jobs": []})
        res = _run_publicaciones_script(monkeypatch, fake_db)
        assert res.rc == 0

    def test_running_with_future_scheduled_time_blocks_and_prints_row(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        row = _job_row("post-running-futuro", "running", timedelta(hours=3))
        fake_db = FakeSupabase({"scheduled_jobs": [row]})
        before = [dict(r) for r in fake_db.store["scheduled_jobs"]]

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert "post-running-futuro" in res.output
        assert "running" in res.output
        assert row["scheduled_time"][:16] in res.output
        assert fake_db.store["scheduled_jobs"] == before

    def test_running_with_past_scheduled_time_blocks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        row = _job_row("post-running-pasado", "running", timedelta(minutes=-5))
        fake_db = FakeSupabase({"scheduled_jobs": [row]})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert "post-running-pasado" in res.output
        assert "running" in res.output

    @pytest.mark.parametrize("status", ["pending", "retrying", "deferred_quota"])
    def test_upcoming_active_statuses_within_10_min_block(
        self, monkeypatch: pytest.MonkeyPatch, status: str
    ) -> None:
        row = _job_row(f"post-{status}-5m", status, timedelta(minutes=5))
        fake_db = FakeSupabase({"scheduled_jobs": [row]})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert f"post-{status}-5m" in res.output
        assert status in res.output
        assert row["scheduled_time"][:16] in res.output

    @pytest.mark.parametrize("status", ["pending", "retrying", "deferred_quota"])
    def test_past_scheduled_time_blocks_and_shows_row(
        self, monkeypatch: pytest.MonkeyPatch, status: str
    ) -> None:
        row = _job_row(f"post-{status}-pasado", status, timedelta(hours=-2))
        fake_db = FakeSupabase({"scheduled_jobs": [row]})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert f"post-{status}-pasado" in res.output
        assert status in res.output

    def test_boundary_just_under_10_min_blocks(self, monkeypatch: pytest.MonkeyPatch) -> None:
        row = _job_row("post-borde-dentro", "pending", timedelta(minutes=9, seconds=30))
        fake_db = FakeSupabase({"scheduled_jobs": [row]})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert "post-borde-dentro" in res.output

    def test_boundary_just_over_10_min_allows_deploy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rows = [
            _job_row("post-borde-fuera-pending", "pending", timedelta(minutes=10, seconds=30)),
            _job_row("post-borde-fuera-retrying", "retrying", timedelta(minutes=11)),
            _job_row("post-borde-fuera-quota", "deferred_quota", timedelta(hours=1)),
        ]
        fake_db = FakeSupabase({"scheduled_jobs": rows})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 0

    def test_terminal_statuses_never_block_even_if_imminent_or_past(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rows = [
            _job_row("post-done", "completed", timedelta(minutes=1)),
            _job_row("post-fail", "failed", timedelta(minutes=-5)),
            _job_row("post-cancel", "cancelled", timedelta(minutes=2)),
        ]
        fake_db = FakeSupabase({"scheduled_jobs": rows})

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 0

    def test_multiple_blocking_rows_all_printed_without_writes(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        rows = [
            _job_row("post-a-run", "running", timedelta(hours=5)),
            _job_row("post-b-retry", "retrying", timedelta(minutes=3)),
            _job_row("post-c-far", "pending", timedelta(hours=2)),
        ]
        fake_db = FakeSupabase({"scheduled_jobs": rows})
        before = [dict(r) for r in fake_db.store["scheduled_jobs"]]

        res = _run_publicaciones_script(monkeypatch, fake_db)

        assert res.rc == 1
        assert "post-a-run" in res.output
        assert "post-b-retry" in res.output
        assert "post-c-far" not in res.output
        assert fake_db.store["scheduled_jobs"] == before

    def test_supabase_query_failure_blocks_with_nonzero(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        res = _run_publicaciones_script(
            monkeypatch,
            _FailingSupabase(),
            catch_exception=True,
        )
        assert res.rc != 0


# ===========================================================================
# Tests de `deploy/deploy.sh` (D4 + spec completa de operación en producción)
# ===========================================================================


class TestDeployScript:
    def test_happy_path_step_order_and_scheduler_polling(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            curl_plan={
                "health": {"http_code": 200, "body": '{"status":"ok"}'},
                "scheduler": [
                    {"http_code": 503, "body": '{"status":"not_running"}'},
                    {"http_code": 503, "body": '{"status":"not_running"}'},
                    {"http_code": 200, "body": '{"status":"running"}'},
                ],
            }
        )

        assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
        assert deploy_sandbox.head_sha() == deploy_sandbox.commit_new

        events = deploy_sandbox.events()
        kinds = deploy_sandbox.event_kinds()

        # Verificar orden exacto de hitos principales
        ci_idx = kinds.index("ci_verde")
        build_idx = kinds.index("docker:build")
        ps_idx = kinds.index("docker:ps")
        exec_idx = kinds.index("docker:exec")
        up_idx = kinds.index("docker:up")
        curl_idx = kinds.index("curl")
        prune_idx = kinds.index("docker:prune")

        assert ci_idx < build_idx < ps_idx < exec_idx < up_idx < curl_idx < prune_idx
        assert "docker:logs" not in kinds

        # ci_verde.py recibió backend-ci.yml y el commit objetivo
        ci_event = events[ci_idx]
        assert "backend-ci.yml" in ci_event
        assert f"resolved={deploy_sandbox.commit_new}" in ci_event

        # publicaciones_proximas.py se pasó por stdin con exec -T
        exec_event = events[exec_idx]
        assert "-T" in exec_event
        assert "publicaciones_proximas" in deploy_sandbox.exec_stdin_file.read_text(
            encoding="utf-8"
        )

        # curl consultó /health/scheduler
        scheduler_curls = [
            ev for ev in events if ev.startswith("curl|") and "/health/scheduler" in ev
        ]
        assert len(scheduler_curls) == 3

    def test_ci_red_aborts_without_touching_git_or_docker(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            ci_rc=1,
            ci_stdout="backend-ci.yml: rojo (deadbee main)",
        )

        assert res.returncode != 0
        assert deploy_sandbox.head_sha() == deploy_sandbox.commit_old
        kinds = deploy_sandbox.event_kinds()
        assert "ci_verde" in kinds
        assert not any(k.startswith("docker:") for k in kinds)
        assert "curl" not in kinds

    def test_ci_unreachable_aborts_without_touching_git_or_docker(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            ci_rc=2,
            ci_stderr="backend-ci.yml: no se pudo consultar",
        )

        assert res.returncode != 0
        assert deploy_sandbox.head_sha() == deploy_sandbox.commit_old
        kinds = deploy_sandbox.event_kinds()
        assert "ci_verde" in kinds
        assert not any(k.startswith("docker:") for k in kinds)
        assert "curl" not in kinds

    def test_origin_main_advances_mid_deploy_deploys_checked_commit(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(advance_main_on_ci=True)

        assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
        assert deploy_sandbox.origin_main_sha() != deploy_sandbox.commit_new
        assert deploy_sandbox.head_sha() == deploy_sandbox.commit_new

    def test_docker_build_failure_stops_before_publications_and_up(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(build_rc=1)

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:build" in kinds
        assert "docker:exec" not in kinds
        assert "docker:up" not in kinds
        assert "docker:prune" not in kinds
        assert "curl" not in kinds

    def test_docker_ps_failure_stops_without_restarting_backend(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(backend_state="error")

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:build" in kinds
        assert "docker:ps" in kinds
        assert "docker:exec" not in kinds
        assert "docker:up" not in kinds
        assert "docker:prune" not in kinds
        assert "curl" not in kinds

    def test_upcoming_publication_blocks_before_up_and_shows_post(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            exec_rc=1,
            exec_out="post_id=post-999 status=running scheduled_time=2027-01-02T16:00:00+00:00",
        )

        assert res.returncode != 0
        combined = f"{res.stdout}\n{res.stderr}"
        assert "post-999" in combined
        kinds = deploy_sandbox.event_kinds()
        assert "docker:build" in kinds
        assert "docker:exec" in kinds
        assert "docker:up" not in kinds
        assert "docker:prune" not in kinds
        assert "curl" not in kinds

    def test_publications_query_error_blocks_before_up(self, deploy_sandbox: DeploySandbox) -> None:
        res = deploy_sandbox.run_deploy(
            exec_rc=2,
            exec_out="RuntimeError: Supabase timeout",
        )

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:exec" in kinds
        assert "docker:up" not in kinds
        assert "docker:prune" not in kinds
        assert "curl" not in kinds

    def test_backend_stopped_warns_and_continues_without_exec(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(backend_state="stopped")

        assert res.returncode == 0, f"stderr={res.stderr}\nstdout={res.stdout}"
        kinds = deploy_sandbox.event_kinds()
        assert "docker:ps" in kinds
        assert "docker:exec" not in kinds
        assert "docker:up" in kinds
        assert "docker:prune" in kinds
        combined = f"{res.stdout}\n{res.stderr}".lower()
        assert any(
            token in combined
            for token in ("publicaci", "parado", "en marcha", "detenido", "no está")
        )

    def test_scheduler_disabled_fails_fast_without_prune(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            curl_plan={
                "health": {"http_code": 200, "body": '{"status":"ok"}'},
                "scheduler": [{"http_code": 200, "body": '{"status":"disabled"}'}],
            }
        )

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:up" in kinds
        assert "docker:prune" not in kinds
        assert deploy_sandbox.total_sleep_seconds() < 10

    def test_scheduler_down_for_3_min_fails_and_prints_logs(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(
            curl_plan={
                "health": {"http_code": 200, "body": '{"status":"ok"}'},
                "scheduler": [{"http_code": 503, "body": '{"status":"not_running"}'}],
            }
        )

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:up" in kinds
        assert "docker:logs" in kinds
        assert "docker:prune" not in kinds
        assert "FAKE_BACKEND_LOG_LINE_42" in f"{res.stdout}\n{res.stderr}"
        assert deploy_sandbox.total_sleep_seconds() >= 170

    def test_diverged_local_main_aborts_before_docker(self, deploy_sandbox: DeploySandbox) -> None:
        (deploy_sandbox.repo / "local_only.txt").write_text("diverged\n", encoding="utf-8")
        _git(deploy_sandbox.repo, "add", "local_only.txt")
        _git(deploy_sandbox.repo, "commit", "-m", "commit local divergido")

        res = deploy_sandbox.run_deploy()

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:build" not in kinds
        assert "docker:up" not in kinds
        assert "docker:prune" not in kinds

    def test_docker_up_failure_stops_before_health_and_prune(
        self, deploy_sandbox: DeploySandbox
    ) -> None:
        res = deploy_sandbox.run_deploy(up_rc=1)

        assert res.returncode != 0
        kinds = deploy_sandbox.event_kinds()
        assert "docker:build" in kinds
        assert "docker:up" in kinds
        assert "curl" not in kinds
        assert "docker:prune" not in kinds
