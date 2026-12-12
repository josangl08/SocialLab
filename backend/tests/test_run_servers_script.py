"""El lanzador MCP debe funcionar como script, no solo importado como módulo."""

import os
import subprocess
import sys

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_run_servers_list_as_script_prints_all_six_servers():
    result = subprocess.run(
        [sys.executable, "mcp/run_servers.py", "--list"],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.count("=== ") == 6
