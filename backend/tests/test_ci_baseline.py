"""Tests desde spec.md y design.md para `.github/scripts/ci_baseline.py`."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / ".github" / "scripts" / "ci_baseline.py"


def _setup_sandbox(tmp_path: Path, baselines: dict[str, int]) -> tuple[Path, Path]:
    gh_dir = tmp_path / "fake_github"
    scripts_dir = gh_dir / "scripts"
    scripts_dir.mkdir(parents=True)
    assert SCRIPT_PATH.is_file(), f"No existe {SCRIPT_PATH}"
    script_copy = scripts_dir / "ci_baseline.py"
    shutil.copy2(SCRIPT_PATH, script_copy)
    (gh_dir / "ci-baseline.json").write_text(json.dumps(baselines), encoding="utf-8")
    return script_copy, gh_dir


def _run_baseline(
    tmp_path: Path,
    baselines: dict[str, int],
    key: str,
    output_content: str | None,
    *,
    cwd: Path | None = None,
    output_name: str = "tool_output.txt",
) -> subprocess.CompletedProcess[str]:
    script_copy, _ = _setup_sandbox(tmp_path, baselines)
    work_dir = cwd if cwd is not None else tmp_path
    work_dir.mkdir(parents=True, exist_ok=True)
    out_file = work_dir / output_name
    if output_content is not None:
        out_file.write_text(output_content, encoding="utf-8")
    out_arg = output_name if cwd is not None else str(out_file)
    return subprocess.run(
        [sys.executable, str(script_copy), key, out_arg],
        cwd=work_dir,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _combined_output(proc: subprocess.CompletedProcess[str]) -> str:
    return f"{proc.stdout}\n{proc.stderr}"


def test_script_loads_via_importlib_and_uses_only_stdlib() -> None:
    assert SCRIPT_PATH.is_file(), f"No existe {SCRIPT_PATH}"
    spec = importlib.util.spec_from_file_location("ci_baseline", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    tree = ast.parse(SCRIPT_PATH.read_text(encoding="utf-8"))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported_roots.add(node.module.split(".")[0])

    non_stdlib = imported_roots - sys.stdlib_module_names
    assert not non_stdlib, f"Dependencias fuera de stdlib: {sorted(non_stdlib)}"


def test_mypy_match_exits_zero(tmp_path: Path) -> None:
    output = (
        "backend/app.py:10: error: Incompatible types\n"
        "Found 138 errors in 36 files (checked 60 source files)\n"
    )
    proc = _run_baseline(tmp_path, {"mypy": 138}, "mypy", output)
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK mypy: 138" in proc.stdout


def test_mypy_success_counts_as_zero_and_matches_zero_baseline(tmp_path: Path) -> None:
    output = "Success: no issues found in 60 source files\n"
    proc = _run_baseline(tmp_path, {"mypy": 0}, "mypy", output)
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK mypy: 0" in proc.stdout


def test_mypy_singular_error_is_parsed(tmp_path: Path) -> None:
    output = "backend/app.py:1: error: Boom\nFound 1 error in 1 file (checked 10 source files)\n"
    proc = _run_baseline(tmp_path, {"mypy": 1}, "mypy", output)
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK mypy: 1" in proc.stdout


@pytest.mark.parametrize(
    ("key", "baseline", "actual", "output"),
    [
        (
            "mypy",
            138,
            140,
            "Found 140 errors in 36 files (checked 60 source files)\n",
        ),
        (
            "ruff",
            3,
            5,
            json.dumps([{"code": "BLE001"}] * 5),
        ),
        (
            "eslint",
            10,
            12,
            json.dumps(
                [
                    {"filePath": "src/A.tsx", "errorCount": 7, "warningCount": 2},
                    {"filePath": "src/B.tsx", "errorCount": 1, "warningCount": 2},
                ]
            ),
        ),
    ],
)
def test_count_increases_fails_with_sube_message(
    tmp_path: Path,
    key: str,
    baseline: int,
    actual: int,
    output: str,
) -> None:
    proc = _run_baseline(tmp_path, {key: baseline}, key, output)
    assert proc.returncode == 1, _combined_output(proc)
    assert f"{key} sube de {baseline} a {actual}" in _combined_output(proc)


@pytest.mark.parametrize(
    ("key", "baseline", "actual", "output"),
    [
        (
            "mypy",
            5,
            0,
            "Success: no issues found in 60 source files\n",
        ),
        (
            "ruff",
            2,
            0,
            "[]",
        ),
        (
            "eslint",
            10,
            4,
            json.dumps([{"filePath": "src/A.tsx", "errorCount": 1, "warningCount": 3}]),
        ),
    ],
)
def test_count_decreases_fails_with_update_message(
    tmp_path: Path,
    key: str,
    baseline: int,
    actual: int,
    output: str,
) -> None:
    proc = _run_baseline(tmp_path, {key: baseline}, key, output)
    assert proc.returncode == 1, _combined_output(proc)
    expected = f"{key} baja de {baseline} a {actual}: actualiza .github/ci-baseline.json a {actual}"
    assert expected in _combined_output(proc)


def test_mypy_found_twice_crash_exits_two(tmp_path: Path) -> None:
    output = (
        "backend/main.py: error: Source file found twice under different module names: "
        '"backend.main" and "main"\n'
    )
    proc = _run_baseline(tmp_path, {"mypy": 138}, "mypy", output)
    assert proc.returncode == 2, _combined_output(proc)
    assert "mypy: no se pudo leer la salida" in _combined_output(proc)


def test_mypy_errors_prevented_further_checking_exits_two(tmp_path: Path) -> None:
    output = (
        "backend/main.py:1: error: invalid syntax\n"
        "Found 2 errors in 1 file (errors prevented further checking)\n"
    )
    proc = _run_baseline(tmp_path, {"mypy": 2}, "mypy", output)
    assert proc.returncode == 2, _combined_output(proc)
    assert "mypy: no se pudo leer la salida" in _combined_output(proc)


@pytest.mark.parametrize("key", ["mypy", "ruff", "eslint"])
@pytest.mark.parametrize("content", ["", "   \n\n"])
def test_empty_output_file_exits_two(tmp_path: Path, key: str, content: str) -> None:
    proc = _run_baseline(tmp_path, {key: 0}, key, content)
    assert proc.returncode == 2, _combined_output(proc)
    assert f"{key}: no se pudo leer la salida" in _combined_output(proc)


@pytest.mark.parametrize("key", ["mypy", "ruff", "eslint"])
def test_missing_output_file_exits_two(tmp_path: Path, key: str) -> None:
    proc = _run_baseline(tmp_path, {key: 0}, key, None)
    assert proc.returncode == 2, _combined_output(proc)
    assert f"{key}: no se pudo leer la salida" in _combined_output(proc)


def test_ruff_json_counts_diagnostics(tmp_path: Path) -> None:
    output = json.dumps([{"code": "F401"}, {"code": "BLE001"}])
    proc = _run_baseline(tmp_path, {"ruff": 2}, "ruff", output)
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK ruff: 2" in proc.stdout


def test_eslint_json_sums_errors_and_warnings(tmp_path: Path) -> None:
    output = json.dumps(
        [
            {"filePath": "src/App.tsx", "errorCount": 2, "warningCount": 1},
            {"filePath": "src/Main.tsx", "errorCount": 0, "warningCount": 3},
        ]
    )
    proc = _run_baseline(tmp_path, {"eslint": 6}, "eslint", output)
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK eslint: 6" in proc.stdout


@pytest.mark.parametrize(
    ("key", "payload"),
    [
        ("ruff", "{invalid json"),
        ("ruff", "{}"),
        ("eslint", "[invalid json"),
        ("eslint", "{}"),
        ("eslint", '[{"filePath": "src/App.tsx"}]'),
    ],
)
def test_invalid_json_output_exits_two(tmp_path: Path, key: str, payload: str) -> None:
    proc = _run_baseline(tmp_path, {key: 0}, key, payload)
    assert proc.returncode == 2, _combined_output(proc)
    assert f"{key}: no se pudo leer la salida" in _combined_output(proc)


@pytest.mark.parametrize("baselines", [{"mypy": 0}, {"bandit": 0}])
def test_unknown_key_exits_two(tmp_path: Path, baselines: dict[str, int]) -> None:
    proc = _run_baseline(tmp_path, baselines, "bandit", "[]")
    assert proc.returncode == 2, _combined_output(proc)
    assert "bandit: no se pudo leer la salida" in _combined_output(proc)


def test_known_key_missing_from_baseline_json_exits_two(tmp_path: Path) -> None:
    proc = _run_baseline(tmp_path, {"ruff": 0}, "mypy", "Success: no issues found\n")
    assert proc.returncode == 2, _combined_output(proc)
    assert "mypy: no se pudo leer la salida" in _combined_output(proc)


def test_runs_from_different_working_directory(tmp_path: Path) -> None:
    other_cwd = tmp_path / "nested" / "frontend"
    output = json.dumps([{"code": "F401"}])
    proc = _run_baseline(
        tmp_path,
        {"ruff": 1},
        "ruff",
        output,
        cwd=other_cwd,
        output_name="ruff.json",
    )
    assert proc.returncode == 0, _combined_output(proc)
    assert "OK ruff: 1" in proc.stdout
