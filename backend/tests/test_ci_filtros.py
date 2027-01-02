"""Tests desde spec.md y design.md (D5) para filtros de CI, `cierre.py` y smoke test Docker.

Cubren:
- openspec/changes/puerta-ci-y-deploy/specs/ci-guardias/spec.md
  (Requirement: Imagen probada con el planificador activo)
  (Requirement: Cada cambio lanza los tests que lo miran)
- openspec/changes/puerta-ci-y-deploy/design.md (D5)

No llaman a GitHub, Docker, VPS ni a la base de datos real.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path, PurePosixPath
import re
import subprocess
from types import ModuleType
from typing import Any

import pytest
import yaml

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
CIERRE_PATH = REPO_ROOT / ".github" / "scripts" / "cierre.py"
ALL_WORKFLOWS = ("backend-ci.yml", "frontend-ci.yml", "e2e.yml")


def _load_workflow(name: str) -> dict[Any, Any]:
    path = WORKFLOWS_DIR / name
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"{name} debe parsearse como diccionario YAML"
    return data


def _get_on_section(workflow: dict[Any, Any], name: str) -> dict[str, Any]:
    # En YAML 1.1 (PyYAML), la clave `on:` sin comillas se parsea como booleano True.
    on_section = workflow.get("on") if "on" in workflow else workflow.get(True)
    assert isinstance(on_section, dict), f"{name} debe definir la sección `on:`"
    return on_section


def _get_event_paths(workflow: dict[Any, Any], name: str, event: str) -> list[str]:
    on_section = _get_on_section(workflow, name)
    event_cfg = on_section.get(event)
    assert isinstance(event_cfg, dict), f"{name} debe definir `on.{event}`"
    paths = event_cfg.get("paths")
    assert isinstance(paths, list) and paths, f"{name} debe definir `on.{event}.paths` no vacío"
    assert all(isinstance(p, str) for p in paths), f"{name}: todas las rutas deben ser cadenas"
    return paths


def _path_matches_github_glob(rel_path: str, pattern: str) -> bool:
    """Comprueba si una ruta POSIX encaja con un patrón `paths` de GitHub Actions."""
    if pattern.endswith("/**"):
        prefix = pattern[:-3].rstrip("/")
        return rel_path == prefix or rel_path.startswith(prefix + "/")
    if "*" not in pattern and "?" not in pattern and "[" not in pattern:
        return rel_path == pattern
    return PurePosixPath(rel_path).match(pattern)


def _matches_any(rel_path: str, patterns: list[str]) -> bool:
    return any(_path_matches_github_glob(rel_path, pattern) for pattern in patterns)


def _normalize_workflow_pattern_to_prefix(pattern: str) -> str:
    """Convierte un patrón de `on.push.paths` en el prefijo de fichero/carpeta para `git ls-files`."""
    cleaned = pattern.strip()
    while cleaned.endswith("/**") or cleaned.endswith("/*"):
        cleaned = cleaned.rsplit("/", 1)[0]
    return cleaned.rstrip("/")


def _load_cierre_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("cierre_under_test", CIERRE_PATH)
    assert spec is not None and spec.loader is not None, f"No se pudo cargar {CIERRE_PATH}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _get_docker_build_job() -> dict[str, Any]:
    workflow = _load_workflow("backend-ci.yml")
    jobs = workflow.get("jobs")
    assert isinstance(jobs, dict), "backend-ci.yml debe definir `jobs`"
    job = jobs.get("docker-build")
    assert isinstance(job, dict), "backend-ci.yml debe definir el job `docker-build`"
    return job


def _get_docker_smoke_step() -> dict[str, Any]:
    job = _get_docker_build_job()
    steps = job.get("steps")
    assert isinstance(steps, list), "docker-build debe definir `steps`"
    for step in steps:
        if isinstance(step, dict) and isinstance(step.get("run"), str):
            if "docker run" in step["run"]:
                return step
    pytest.fail("No se encontró ningún paso con `docker run` en el job `docker-build`")


def _init_temp_git_repo(tmp_path: Path) -> Path:
    """Crea un repositorio git mínimo con ficheros de despliegue y workflows."""
    files = {
        "backend/main.py": "print('ok')\n",
        "deploy/deploy.sh": "#!/bin/bash\necho v1\n",
        "deploy/publicaciones_proximas.py": "print('ok')\n",
        "docker-compose.yml": "services: {}\n",
        ".github/workflows/backend-ci.yml": "name: b\n",
        ".github/workflows/e2e.yml": "name: e\n",
        ".github/scripts/cierre.py": "# stub\n",
        ".github/ci-baseline.json": "{}\n",
        "frontend/src/App.tsx": "export default function App() { return null; }\n",
        "docs/diseno/baseline-colores.json": "{}\n",
    }
    for rel, content in files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(
        ["git", "config", "user.email", "test@sociallab.local"], cwd=tmp_path, check=True
    )
    subprocess.run(["git", "config", "user.name", "SocialLab Test"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=tmp_path, check=True)
    return tmp_path


class TestWorkflowPathsConsistency:
    """Requirement: Cada cambio lanza los tests que lo miran (workflows)."""

    @pytest.mark.parametrize("workflow_name", ALL_WORKFLOWS)
    def test_push_and_pull_request_paths_are_identical(self, workflow_name: str) -> None:
        workflow = _load_workflow(workflow_name)
        push_paths = _get_event_paths(workflow, workflow_name, "push")
        pr_paths = _get_event_paths(workflow, workflow_name, "pull_request")

        assert len(push_paths) == len(set(push_paths)), (
            f"{workflow_name}: `on.push.paths` tiene entradas duplicadas"
        )
        assert len(pr_paths) == len(set(pr_paths)), (
            f"{workflow_name}: `on.pull_request.paths` tiene entradas duplicadas"
        )
        assert set(push_paths) == set(pr_paths), (
            f"{workflow_name}: `on.push.paths` ({push_paths}) != `on.pull_request.paths` ({pr_paths})"
        )

    @pytest.mark.parametrize("event", ("push", "pull_request"))
    def test_backend_ci_triggers_on_deploy_and_docker_compose(self, event: str) -> None:
        workflow = _load_workflow("backend-ci.yml")
        paths = _get_event_paths(workflow, "backend-ci.yml", event)

        assert "deploy/**" in paths, f"backend-ci.yml (`on.{event}.paths`) debe incluir `deploy/**`"
        assert "docker-compose.yml" in paths, (
            f"backend-ci.yml (`on.{event}.paths`) debe incluir `docker-compose.yml`"
        )
        assert _matches_any("deploy/deploy.sh", paths)
        assert _matches_any("deploy/publicaciones_proximas.py", paths)
        assert _matches_any("docker-compose.yml", paths)

    @pytest.mark.parametrize("event", ("push", "pull_request"))
    def test_backend_ci_triggers_on_all_workflows(self, event: str) -> None:
        workflow = _load_workflow("backend-ci.yml")
        paths = _get_event_paths(workflow, "backend-ci.yml", event)

        assert ".github/workflows/**" in paths, (
            f"backend-ci.yml (`on.{event}.paths`) debe incluir `.github/workflows/**` "
            "porque los tests leen los tres workflows"
        )
        assert ".github/workflows/backend-ci.yml" not in paths, (
            f"backend-ci.yml (`on.{event}.paths`) debe sustituir "
            "`.github/workflows/backend-ci.yml` por `.github/workflows/**`"
        )
        for wf in ALL_WORKFLOWS:
            assert _matches_any(f".github/workflows/{wf}", paths)

    @pytest.mark.parametrize("event", ("push", "pull_request"))
    def test_e2e_triggers_on_design_references(self, event: str) -> None:
        workflow = _load_workflow("e2e.yml")
        paths = _get_event_paths(workflow, "e2e.yml", event)

        assert "docs/diseno/referencias/**" in paths, (
            f"e2e.yml (`on.{event}.paths`) debe incluir `docs/diseno/referencias/**`"
        )
        assert _matches_any("docs/diseno/referencias/planner.png", paths)


class TestCierreEntradasCoverage:
    """Requirement: Cada cambio lanza los tests que lo miran (cierre local)."""

    def test_cierre_pytest_entradas_covers_all_backend_ci_paths(self) -> None:
        cierre = _load_cierre_module()
        entradas_pytest: list[str] = list(cierre.ENTRADAS["pytest"])

        workflow = _load_workflow("backend-ci.yml")
        backend_paths = _get_event_paths(workflow, "backend-ci.yml", "push")

        # Rutas obligatorias según D5, además de todo lo declarado en backend-ci.yml.
        required_prefixes = {
            "deploy",
            "docker-compose.yml",
            ".github/workflows",
            *(_normalize_workflow_pattern_to_prefix(p) for p in backend_paths),
        }

        def _is_covered(prefix: str) -> bool:
            return any(
                entry == prefix or prefix.startswith(entry.rstrip("/") + "/")
                for entry in entradas_pytest
            )

        missing = sorted(p for p in required_prefixes if not _is_covered(p))
        assert not missing, (
            f"`ENTRADAS['pytest']` en cierre.py no cubre estas rutas de Backend CI / D5: {missing}. "
            f"Actual: {entradas_pytest}"
        )

    @pytest.mark.parametrize(
        "rel_path",
        (
            "deploy/deploy.sh",
            "docker-compose.yml",
            ".github/workflows/e2e.yml",
        ),
    )
    def test_cierre_huella_invalidates_when_watched_file_changes(
        self, tmp_path: Path, rel_path: str
    ) -> None:
        """Scenario: Cierre local tras cambiar el despliegue."""
        repo = _init_temp_git_repo(tmp_path)
        cierre = _load_cierre_module()

        huella_antes = cierre.huella(repo, "pytest")
        target = repo / rel_path
        target.write_text(target.read_text(encoding="utf-8") + "# cambio\n", encoding="utf-8")
        huella_despues = cierre.huella(repo, "pytest")

        assert huella_despues != huella_antes, (
            f"Cambiar `{rel_path}` no cambió `cierre.huella(..., 'pytest')`; "
            "el cierre local reutilizaría un verde antiguo"
        )


class TestDockerBuildSchedulerSmokeTest:
    """Requirement: Imagen probada con el planificador activo."""

    def test_docker_build_declares_disposable_postgres_service(self) -> None:
        job = _get_docker_build_job()
        services = job.get("services")
        assert isinstance(services, dict) and services, (
            "El job `docker-build` debe declarar un servicio Postgres desechable en `services`"
        )

        postgres_services = [
            cfg
            for cfg in services.values()
            if isinstance(cfg, dict)
            and isinstance(cfg.get("image"), str)
            and cfg["image"].startswith("postgres")
        ]
        assert postgres_services, (
            "El job `docker-build` debe incluir un servicio con imagen `postgres*`"
        )

        pg = postgres_services[0]
        ports = pg.get("ports")
        assert isinstance(ports, list) and any(
            str(port).strip() in {"5432:5432", "5432"} for port in ports
        ), "El servicio Postgres debe exponer el puerto 5432"

        env = pg.get("env")
        assert isinstance(env, dict) and env.get("POSTGRES_PASSWORD"), (
            "El servicio Postgres debe configurar `POSTGRES_PASSWORD` en `env`"
        )

    def test_docker_smoke_runs_with_scheduler_enabled_and_host_network(self) -> None:
        step = _get_docker_smoke_step()
        script: str = step["run"]

        assert re.search(r"SCHEDULER_ENABLED=['\"]?true['\"]?(?:\s|\\|$)", script), (
            "El smoke test de la imagen debe arrancar con `SCHEDULER_ENABLED=true`"
        )
        assert not re.search(r"SCHEDULER_ENABLED=['\"]?false['\"]?", script), (
            "El smoke test con planificador activo sustituye al modo pasivo (`SCHEDULER_ENABLED=false`)"
        )
        assert re.search(r"--network(?:=|\s+)host(?:\s|\\|$)", script), (
            "El contenedor debe arrancar con `--network host` para conectar al Postgres del job"
        )

    def test_docker_smoke_uses_postgresql_scheme_against_local_db(self) -> None:
        step = _get_docker_smoke_step()
        script: str = step["run"]

        match = re.search(r"DATABASE_URL=['\"]?([^\s'\"\\]+)['\"]?", script)
        assert match is not None, (
            "El smoke test debe pasar `DATABASE_URL` al contenedor con el Postgres desechable"
        )
        db_url = match.group(1)
        assert db_url.startswith("postgresql://"), (
            f"`DATABASE_URL` debe usar el esquema exacto `postgresql://` (como producción) "
            f"para detectar fallos de driver/SQLAlchemy; actual: {db_url!r}"
        )
        assert "@localhost:5432/" in db_url or "@127.0.0.1:5432/" in db_url, (
            f"`DATABASE_URL` debe apuntar al Postgres desechable local en el puerto 5432; "
            f"actual: {db_url!r}"
        )

    def test_docker_smoke_does_not_contact_production_services(self) -> None:
        """Scenario: Sin servicios reales."""
        step = _get_docker_smoke_step()
        script: str = step["run"]

        match = re.search(r"SUPABASE_URL=['\"]?([^\s'\"\\]+)['\"]?", script)
        assert match is not None, "El smoke test debe fijar `SUPABASE_URL` a una dirección local"
        supabase_url = match.group(1)
        assert supabase_url == "http://127.0.0.1:9", (
            f"`SUPABASE_URL` debe apuntar a `http://127.0.0.1:9` (puerto local sin respuesta) "
            f"en lugar de un host externo; actual: {supabase_url!r}"
        )
        assert "secrets." not in script, (
            "El smoke test de la imagen no debe usar secretos ni servicios de producción"
        )

    def test_docker_smoke_checks_health_and_scheduler_running_and_dumps_logs(self) -> None:
        """Scenarios: La imagen arranca bien / Dependencia que rompe el planificador."""
        step = _get_docker_smoke_step()
        script: str = step["run"]

        assert re.search(r"/health(?![/\w-])", script), (
            "El smoke test debe comprobar `GET /health` (200)"
        )
        assert "/health/scheduler" in script, "El smoke test debe comprobar `GET /health/scheduler`"
        assert re.search(r"running", script), (
            "El smoke test debe exigir que `/health/scheduler` devuelva estado `running`"
        )
        assert "docker logs" in script, (
            "Si el planificador o la imagen fallan, el smoke test debe mostrar `docker logs`"
        )
        assert "exit 1" in script, (
            "Si la comprobación no pasa, el paso debe terminar con código de error (`exit 1`)"
        )
