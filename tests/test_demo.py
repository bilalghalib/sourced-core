"""Keep the published lifecycle replay faithful to the executable example."""

import json
import subprocess
import sys
from pathlib import Path


def test_browser_replay_matches_real_store_results() -> None:
    root = Path(__file__).resolve().parents[1]
    fixture = root / "docs" / "demo-data.js"
    module = fixture.read_text(encoding="utf-8")
    recorded = json.loads(module.split("export const demoData = ", 1)[1].rstrip().removesuffix(";"))
    result = subprocess.run(
        [sys.executable, "-m", "examples.friday_demo", "--json"],
        cwd=root, check=True, capture_output=True, text=True, encoding="utf-8",
    )
    assert recorded == json.loads(result.stdout)
