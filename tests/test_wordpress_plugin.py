"""The WordPress plugin's shortcodes, run with PHP against small stand-ins for WordPress's own functions."""

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.mark.skipif(shutil.which("php") is None, reason="needs PHP")
def test_wordpress_plugin_shortcodes() -> None:
    for path in ("wordpress/sourced-quotes/sourced-quotes.php", "tests/wordpress_plugin_check.php"):
        lint = subprocess.run(["php", "-l", path], cwd=ROOT, capture_output=True, text=True)
        assert lint.returncode == 0, lint.stdout + lint.stderr
    done = subprocess.run(["php", "tests/wordpress_plugin_check.php"], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_plugin_ships_the_same_script_as_the_library() -> None:
    plugin = (ROOT / "wordpress" / "sourced-quotes" / "sourced-embed.js").read_bytes()
    assert plugin == (ROOT / "js" / "dist" / "sourced-embed.js").read_bytes()
