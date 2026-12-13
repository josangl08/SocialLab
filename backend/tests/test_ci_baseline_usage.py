"""La guardia de línea base sale con 2 (no con 1) si se invoca con argumentos de más o de menos."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "ci_baseline.py"


@pytest.mark.parametrize("args", [[], ["ruff"], ["ruff", "a.json", "sobra"]])
def test_wrong_argument_count_exits_two_with_usage(args: list[str]) -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 2
    assert "uso:" in proc.stdout
    assert "Traceback" not in proc.stderr
