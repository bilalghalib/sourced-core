"""Keep the published lifecycle replay faithful to the executable example."""

import json
from pathlib import Path

from examples.friday_demo import run_demo


def test_browser_replay_matches_real_store_results() -> None:
    fixture = Path(__file__).resolve().parents[1] / "docs" / "demo-data.js"
    module = fixture.read_text(encoding="utf-8")
    recorded = json.loads(module.split("export const demoData = ", 1)[1].rstrip().removesuffix(";"))
    assert recorded == run_demo()
