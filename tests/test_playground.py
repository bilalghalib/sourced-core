"""The playground page carries a copy of the TypeScript quote check; it must not drift from the source file."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _node_can_strip_types() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    probe = subprocess.run(
        [node, "-e", "process.exit(typeof require('node:module').stripTypeScriptTypes === 'function' ? 0 : 1)"],
        capture_output=True,
    )
    return probe.returncode == 0


def test_playground_page_has_no_network_references():
    page = (ROOT / "playground" / "index.html").read_text(encoding="utf-8")
    assert "<script src" not in page and "<link" not in page and "fetch(" not in page and "XMLHttpRequest" not in page


@pytest.mark.skipif(not _node_can_strip_types(), reason="needs Node 22.13 or newer")
def test_playground_quote_check_matches_the_typescript_file():
    done = subprocess.run(["node", "playground/build.mjs", "--check"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
