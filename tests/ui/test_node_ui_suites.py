"""Run the offline Node UI suites (app.js in a VM harness) as part of pytest, so a full run covers the UI."""
import shutil
import subprocess
from pathlib import Path

import pytest

SUITES = ("final_ui_cloud_connection.cjs", "r03_browser_races.cjs")


@pytest.mark.parametrize("suite", SUITES)
def test_node_ui_suite(suite):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is not installed")
    result = subprocess.run([node, "--test", str(Path(__file__).with_name(suite))], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=300)
    assert result.returncode == 0, result.stdout[-4000:] + result.stderr[-2000:]
