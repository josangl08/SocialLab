"""Tests desde spec.md y design.md (D1) para `.github/scripts/ci_verde.py`.

Cubren:
- openspec/changes/puerta-ci-y-deploy/specs/operacion-produccion/spec.md
  (Requirement: Desplegar solo código comprobado)
- openspec/changes/puerta-ci-y-deploy/design.md (D1)

Cómo se prueba el script:
- Repositorio git temporal por test (nunca llama a GitHub ni a la base real).
- Respuesta de la API sustituida en el módulo vía `urllib.request.urlopen`.
- Se ejecuta el entrypoint real del script con `runpy.run_path`.
"""

from __future__ import annotations

import ast
from collections.abc import Callable
from dataclasses import dataclass, field
import io
import json
from pathlib import Path
import runpy
import subprocess
import sys
from typing import Any
import urllib.error
from urllib.parse import parse_qs, urlparse
import urllib.request

import pytest
import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
SCRIPT_PATH = REPO_ROOT / ".github" / "scripts" / "ci_verde.py"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
DEFAULT_WORKFLOWS = ("backend-ci.yml", "frontend-ci.yml", "e2e.yml")

SIMPLE_BACKEND_WORKFLOW = """name: Backend CI
on:
  push:
    branches: ["main", "change/**"]
    paths:
      - "backend/**"
      - ".github/workflows/backend-ci.yml"
  pull_request:
    branches: ["main"]
    paths:
      - "solo-pr/**"
"""

SIMPLE_FRONTEND_WORKFLOW = """name: Frontend CI
on:
  push:
    branches: ["main"]
    paths:
      - "frontend/**"
      - ".github/workflows/frontend-ci.yml"
"""

SIMPLE_E2E_WORKFLOW = """name: E2E
on:
  push:
    branches: ["main"]
    paths:
      - "frontend/**"
      - ".github/workflows/e2e.yml"
"""


@dataclass
class RecordedRequest:
    url: str
    headers: dict[str, str]
    timeout: Any


@dataclass
class FakeHTTPResponse:
    body: bytes
    status: int = 200

    def read(self) -> bytes:
        return self.body

    def getcode(self) -> int:
        return self.status

    def __enter__(self) -> FakeHTTPResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


@dataclass
class RunResult:
    rc: int
    stdout: str
    stderr: str
    requests: list[RecordedRequest] = field(default_factory=list)

    @property
    def combined(self) -> str:
        return f"{self.stdout}\n{self.stderr}"


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _init_repo(
    tmp_path: Path,
    *,
    remote_url: str | None = "https://github.com/acme/sociallab.git",
    workflows: dict[str, str] | None = None,
) -> tuple[Path, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "checkout", "-b", "main")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    if remote_url is not None:
        _git(repo, "remote", "add", "origin", remote_url)

    wf_map = (
        workflows
        if workflows is not None
        else {
            "backend-ci.yml": SIMPLE_BACKEND_WORKFLOW,
            "frontend-ci.yml": SIMPLE_FRONTEND_WORKFLOW,
            "e2e.yml": SIMPLE_E2E_WORKFLOW,
        }
    )
    wf_dir = repo / ".github" / "workflows"
    wf_dir.mkdir(parents=True, exist_ok=True)
    for name, content in wf_map.items():
        (wf_dir / name).write_text(content, encoding="utf-8")

    (repo / "backend").mkdir(exist_ok=True)
    (repo / "backend" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "frontend").mkdir(exist_ok=True)
    (repo / "frontend" / "app.ts").write_text("export const x = 1;\n", encoding="utf-8")
    (repo / "README.md").write_text("inicio\n", encoding="utf-8")

    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "commit inicial")
    sha = _git(repo, "rev-parse", "HEAD")
    return repo, sha


def _commit_file(repo: Path, rel_path: str, content: str, message: str) -> str:
    target = repo / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    _git(repo, "add", rel_path)
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _make_run(
    head_sha: str,
    *,
    status: str = "completed",
    conclusion: str | None = "success",
    head_branch: str = "main",
    run_started_at: str = "2027-01-01T12:00:00Z",
    created_at: str | None = None,
) -> dict[str, Any]:
    return {
        "head_sha": head_sha,
        "head_branch": head_branch,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": run_started_at,
        "created_at": created_at or run_started_at,
    }


def _invoke_ci_verde(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    repo: Path,
    args: list[str],
    responder: Callable[[str], FakeHTTPResponse | bytes | dict[str, Any]],
) -> RunResult:
    assert SCRIPT_PATH.is_file(), f"No existe {SCRIPT_PATH}"
    recorded: list[RecordedRequest] = []

    def fake_urlopen(
        req: str | urllib.request.Request,
        data: Any = None,
        timeout: Any = None,
        **_kwargs: Any,
    ) -> FakeHTTPResponse:
        del data
        if isinstance(req, urllib.request.Request):
            url = req.full_url
            headers = {k.lower(): v for k, v in req.header_items()}
        else:
            url = str(req)
            headers = {}
        recorded.append(RecordedRequest(url=url, headers=headers, timeout=timeout))
        result = responder(url)
        if isinstance(result, FakeHTTPResponse):
            return result
        if isinstance(result, bytes):
            return FakeHTTPResponse(body=result)
        return FakeHTTPResponse(body=json.dumps(result).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT_PATH), *args])
    monkeypatch.chdir(repo)

    rc = 0
    try:
        runpy.run_path(str(SCRIPT_PATH), run_name="__main__")
    except SystemExit as exc:
        if exc.code is None:
            rc = 0
        elif isinstance(exc.code, int):
            rc = exc.code
        else:
            rc = 1

    captured = capsys.readouterr()
    return RunResult(rc=rc, stdout=captured.out, stderr=captured.err, requests=recorded)


def _runs_responder(runs_by_workflow: dict[str, list[dict[str, Any]]]) -> Callable[[str], Any]:
    def _respond(url: str) -> dict[str, Any]:
        for workflow, runs in runs_by_workflow.items():
            if f"/actions/workflows/{workflow}/runs" in url:
                return {"workflow_runs": runs}
        raise AssertionError(f"URL inesperada en test: {url}")

    return _respond


# ---------------------------------------------------------------------------
# 1. Existencia y restricción de biblioteca estándar (D1)
# ---------------------------------------------------------------------------


def test_script_existe_y_usa_solo_biblioteca_estandar() -> None:
    assert SCRIPT_PATH.is_file(), f"No existe {SCRIPT_PATH}"
    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"), filename=str(SCRIPT_PATH))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])

    non_stdlib = sorted(mod for mod in imported if mod not in sys.stdlib_module_names)
    assert non_stdlib == [], f"ci_verde.py solo puede usar biblioteca estándar; usa: {non_stdlib}"


# ---------------------------------------------------------------------------
# 2. Contenido verde, commits sin impacto y merge con ejecución en curso
# ---------------------------------------------------------------------------


def test_contenido_verde_devuelve_cero_y_usa_peticion_esperada(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha = _init_repo(tmp_path)
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha, head_branch="change/prueba")]}),
    )

    assert res.rc == 0
    assert "backend-ci.yml" in res.stdout
    assert sha[:7] in res.stdout
    assert "change/prueba" in res.stdout
    assert len(res.requests) == 1

    req = res.requests[0]
    parsed = urlparse(req.url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "api.github.com"
    assert parsed.path == "/repos/acme/sociallab/actions/workflows/backend-ci.yml/runs"
    qs = parse_qs(parsed.query)
    assert qs.get("event") == ["push"]
    assert qs.get("per_page") == ["100"]
    assert "authorization" not in req.headers
    assert req.timeout == 15


def test_commit_solo_documentacion_reutiliza_verde_anterior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha_verde = _init_repo(tmp_path)
    _commit_file(repo, "README.md", "solo documentacion\n", "docs: actualizar readme")

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha_verde, head_branch="main")]}),
    )

    assert res.rc == 0
    assert sha_verde[:7] in res.stdout


def test_cambio_en_subdirectorio_de_ruta_vigilada_invalida_verde_anterior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha_verde = _init_repo(tmp_path)
    _commit_file(
        repo, "backend/services/nuevo.py", "def f() -> int:\n    return 1\n", "feat: nuevo"
    )

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha_verde, head_branch="main")]}),
    )

    assert res.rc == 1
    assert "sin ejecuci" in res.combined.lower()


def test_merge_identico_con_ejecucion_en_curso_y_verde_anterior_es_verde(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, _ = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "change/feature")
    sha_rama = _commit_file(repo, "backend/app.py", "x = 2\n", "feat: cambio en rama")
    _git(repo, "checkout", "main")
    _git(repo, "merge", "--no-ff", "change/feature", "-m", "merge feature")
    sha_merge = _git(repo, "rev-parse", "HEAD")

    runs = [
        _make_run(
            sha_merge,
            status="in_progress",
            conclusion=None,
            head_branch="main",
            run_started_at="2027-01-01T12:05:00Z",
        ),
        _make_run(
            sha_rama,
            status="completed",
            conclusion="success",
            head_branch="change/feature",
            run_started_at="2027-01-01T12:00:00Z",
        ),
    ]
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": runs}),
    )

    assert res.rc == 0
    assert sha_rama[:7] in res.stdout
    assert "change/feature" in res.stdout


# ---------------------------------------------------------------------------
# 3. Orden por run_started_at (relanzado), cancelado, rojo, en curso y SHA desconocido
# ---------------------------------------------------------------------------


def test_relanzado_verde_gana_por_run_started_at_sobre_rojo_mas_reciente_en_created_at(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha = _init_repo(tmp_path)
    runs = [
        _make_run(
            sha,
            status="completed",
            conclusion="failure",
            head_branch="main",
            created_at="2027-01-01T11:00:00Z",
            run_started_at="2027-01-01T11:00:00Z",
        ),
        _make_run(
            sha,
            status="completed",
            conclusion="success",
            head_branch="main",
            created_at="2027-01-01T10:00:00Z",
            run_started_at="2027-01-01T13:00:00Z",
        ),
    ]
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": runs}),
    )

    assert res.rc == 0


def test_relanzado_rojo_gana_por_run_started_at_sobre_verde_anterior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha = _init_repo(tmp_path)
    runs = [
        _make_run(
            sha,
            status="completed",
            conclusion="success",
            head_branch="main",
            created_at="2027-01-01T11:00:00Z",
            run_started_at="2027-01-01T11:00:00Z",
        ),
        _make_run(
            sha,
            status="completed",
            conclusion="failure",
            head_branch="main",
            created_at="2027-01-01T10:00:00Z",
            run_started_at="2027-01-01T13:00:00Z",
        ),
    ]
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": runs}),
    )

    assert res.rc == 1
    assert "verde" not in res.stdout.lower()


@pytest.mark.parametrize(
    ("ultima_conclusion", "anterior_conclusion", "expected_rc"),
    [
        ("cancelled", "success", 0),
        ("skipped", "success", 0),
        ("cancelled", "failure", 1),
        ("cancelled", None, 1),
        ("skipped", None, 1),
    ],
)
def test_cancelado_y_omitido_no_concluyen_nada(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    ultima_conclusion: str,
    anterior_conclusion: str | None,
    expected_rc: int,
) -> None:
    repo, sha = _init_repo(tmp_path)
    runs = [
        _make_run(
            sha,
            status="completed",
            conclusion=ultima_conclusion,
            run_started_at="2027-01-01T12:10:00Z",
        )
    ]
    if anterior_conclusion is not None:
        runs.append(
            _make_run(
                sha,
                status="completed",
                conclusion=anterior_conclusion,
                run_started_at="2027-01-01T12:00:00Z",
            )
        )

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": runs}),
    )

    assert res.rc == expected_rc


@pytest.mark.parametrize(
    ("status", "conclusion"),
    [
        ("completed", "failure"),
        ("completed", "timed_out"),
        ("in_progress", None),
        ("queued", None),
    ],
)
def test_sin_verde_devuelve_uno_y_no_afirma_verde(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: str,
    conclusion: str | None,
) -> None:
    repo, sha = _init_repo(tmp_path)
    runs = [_make_run(sha, status=status, conclusion=conclusion)]

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": runs}),
    )

    assert res.rc == 1
    assert "verde" not in res.stdout.lower()


def test_lista_vacia_devuelve_uno_sin_ejecucion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, _ = _init_repo(tmp_path)
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": []}),
    )

    assert res.rc == 1
    assert "sin ejecuci" in res.combined.lower()


def test_sha_desconocido_se_descarta_y_no_rompe_la_consulta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha = _init_repo(tmp_path)
    sha_desconocido = "deadbeef" * 5

    # Solo SHA desconocido (aunque sea success): se descarta -> sin ejecución (código 1, no 0 ni 2)
    res_solo = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha_desconocido, conclusion="success")]}),
    )
    assert res_solo.rc == 1
    assert "sin ejecuci" in res_solo.combined.lower()

    # SHA desconocido más reciente en rojo + SHA conocido en verde: se descarta el desconocido -> 0
    res_mix = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder(
            {
                "backend-ci.yml": [
                    _make_run(
                        sha_desconocido,
                        conclusion="failure",
                        run_started_at="2027-01-01T14:00:00Z",
                    ),
                    _make_run(
                        sha,
                        conclusion="success",
                        run_started_at="2027-01-01T12:00:00Z",
                    ),
                ]
            }
        ),
    )
    assert res_mix.rc == 0


# ---------------------------------------------------------------------------
# 4. Errores de API, red y JSON roto -> código 2, nunca «sin ejecución»
# ---------------------------------------------------------------------------


def _http_error(code: int, url: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        url=url,
        code=code,
        msg=f"HTTP {code}",
        hdrs=None,  # type: ignore[arg-type]
        fp=io.BytesIO(b"error"),
    )


@pytest.mark.parametrize(
    "failure_kind",
    ["http_403", "http_404", "http_500", "url_error", "timeout", "json_roto", "json_sin_clave"],
)
def test_errores_de_api_devuelven_codigo_dos_y_dicen_no_se_pudo_consultar(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure_kind: str,
) -> None:
    repo, _ = _init_repo(tmp_path)

    def responder(url: str) -> FakeHTTPResponse | bytes | dict[str, Any]:
        if failure_kind == "http_403":
            raise _http_error(403, url)
        if failure_kind == "http_404":
            raise _http_error(404, url)
        if failure_kind == "http_500":
            raise _http_error(500, url)
        if failure_kind == "url_error":
            raise urllib.error.URLError("network unreachable")
        if failure_kind == "timeout":
            raise TimeoutError("timed out")
        if failure_kind == "json_roto":
            return b"{esto no es json"
        return {"otro_campo": []}

    res = _invoke_ci_verde(monkeypatch, capsys, repo, ["backend-ci.yml"], responder)

    assert res.rc == 2
    salida = res.combined.lower()
    assert "no se pudo consultar" in salida
    assert "sin ejecuci" not in salida


# ---------------------------------------------------------------------------
# 5. Remotos, --commit REF, workflows por defecto y errores de configuración
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("remote_url", "expected_owner_repo"),
    [
        ("https://github.com/MiOrg/MiRepo.git", "MiOrg/MiRepo"),
        ("https://github.com/MiOrg/MiRepo", "MiOrg/MiRepo"),
        ("git@github.com:MiOrg/MiRepo.git", "MiOrg/MiRepo"),
        ("git@github.com:MiOrg/MiRepo", "MiOrg/MiRepo"),
    ],
)
def test_remoto_https_y_ssh_construyen_url_de_api_correcta(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    remote_url: str,
    expected_owner_repo: str,
) -> None:
    repo, sha = _init_repo(tmp_path, remote_url=remote_url)
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha)]}),
    )

    assert res.rc == 0
    assert len(res.requests) == 1
    assert f"/repos/{expected_owner_repo}/actions/workflows/backend-ci.yml/runs" in (
        res.requests[0].url
    )


def test_sin_remoto_origin_devuelve_codigo_dos(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, _ = _init_repo(tmp_path, remote_url=None)
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["backend-ci.yml"],
        _runs_responder({"backend-ci.yml": []}),
    )

    assert res.rc == 2
    assert "sin ejecuci" not in res.combined.lower()


def test_commit_ref_explicito_lee_paths_de_ref_y_no_del_working_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha_base = _init_repo(tmp_path)
    _commit_file(repo, "backend/app.py", "x = 99\n", "feat: cambio posterior")
    # Corromper el workflow en el working tree: --commit sha_base debe leerlo de git show
    (repo / ".github" / "workflows" / "backend-ci.yml").write_text("roto", encoding="utf-8")

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["--commit", sha_base, "backend-ci.yml"],
        _runs_responder({"backend-ci.yml": [_make_run(sha_base)]}),
    )

    assert res.rc == 0
    assert sha_base[:7] in res.stdout


def test_workflow_sin_paths_o_inexistente_en_ref_devuelve_codigo_dos(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workflow_sin_paths = """name: Sin paths
on:
  push:
    branches: ["main"]
"""
    repo, sha = _init_repo(
        tmp_path,
        workflows={"sin-paths.yml": workflow_sin_paths},
    )

    res_sin_paths = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["sin-paths.yml"],
        _runs_responder({"sin-paths.yml": [_make_run(sha)]}),
    )
    assert res_sin_paths.rc == 2
    assert "sin ejecuci" not in res_sin_paths.combined.lower()

    res_inexistente = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["no-existe.yml"],
        _runs_responder({"no-existe.yml": [_make_run(sha)]}),
    )
    assert res_inexistente.rc == 2
    assert "sin ejecuci" not in res_inexistente.combined.lower()


def test_por_defecto_comprueba_los_tres_workflows_y_reporta_una_linea_por_workflow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, sha = _init_repo(tmp_path)

    # Todos verdes -> 0
    res_ok = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        [],
        _runs_responder({wf: [_make_run(sha)] for wf in DEFAULT_WORKFLOWS}),
    )
    assert res_ok.rc == 0
    lines_ok = [line for line in res_ok.stdout.splitlines() if line.strip()]
    assert len(lines_ok) == 3
    for wf in DEFAULT_WORKFLOWS:
        assert any(wf in line for line in lines_ok)

    # Uno rojo -> 1, sigue informando de los tres
    res_rojo = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        [],
        _runs_responder(
            {
                "backend-ci.yml": [_make_run(sha, conclusion="success")],
                "frontend-ci.yml": [_make_run(sha, conclusion="failure")],
                "e2e.yml": [_make_run(sha, conclusion="success")],
            }
        ),
    )
    assert res_rojo.rc == 1
    lines_rojo = [line for line in res_rojo.stdout.splitlines() if line.strip()]
    assert len(lines_rojo) == 3

    # Uno falla al consultar -> 2
    def responder_error_en_uno(url: str) -> dict[str, Any]:
        if "/e2e.yml/" in url:
            raise _http_error(403, url)
        return {"workflow_runs": [_make_run(sha, conclusion="success")]}

    res_err = _invoke_ci_verde(monkeypatch, capsys, repo, [], responder_error_en_uno)
    assert res_err.rc == 2
    assert "no se pudo consultar" in res_err.combined.lower()


def test_argumento_desconocido_devuelve_codigo_dos(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo, _ = _init_repo(tmp_path)
    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        ["--opcion-inexistente"],
        _runs_responder({}),
    )
    assert res.rc == 2


# ---------------------------------------------------------------------------
# 6. Rutas leídas de los tres workflows reales iguales a las de PyYAML
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("workflow", DEFAULT_WORKFLOWS)
def test_rutas_leidas_de_workflows_reales_coinciden_con_pyyaml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    workflow: str,
) -> None:
    real_wf_path = WORKFLOWS_DIR / workflow
    assert real_wf_path.is_file(), f"No existe {real_wf_path}"
    raw_yaml = real_wf_path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw_yaml)
    on_section = parsed.get(True) if True in parsed else parsed.get("on")
    assert isinstance(on_section, dict)
    expected_paths = list(on_section["push"]["paths"])
    assert expected_paths, f"{workflow} no tiene on.push.paths"

    repo, sha_base = _init_repo(tmp_path, workflows={workflow: raw_yaml})
    # Segundo commit fuera de las rutas para obligar a ejecutar `git diff <sha_base> HEAD -- ...`
    _commit_file(repo, "NOTA_DOC.md", "cambio fuera de rutas\n", "docs: nota")

    diff_pathspecs: list[list[str]] = []
    real_subprocess_run = subprocess.run

    def spy_subprocess_run(*args: Any, **kwargs: Any) -> Any:
        cmd = args[0] if args else kwargs.get("args")
        if (
            isinstance(cmd, (list, tuple))
            and len(cmd) >= 2
            and cmd[0] == "git"
            and "--" in cmd
            and "diff" in cmd[: cmd.index("--")]
        ):
            idx = cmd.index("--")
            diff_pathspecs.append([str(p) for p in cmd[idx + 1 :]])
        return real_subprocess_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy_subprocess_run)

    res = _invoke_ci_verde(
        monkeypatch,
        capsys,
        repo,
        [workflow],
        _runs_responder({workflow: [_make_run(sha_base)]}),
    )

    assert res.rc == 0
    assert diff_pathspecs, f"No se observó llamada a `git diff -- <rutas>` para {workflow}"

    observed = [p.removeprefix(":(glob)") for p in diff_pathspecs[-1]]
    assert observed == expected_paths
