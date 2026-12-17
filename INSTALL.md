# Installing sourced-core

## Try it from a public checkout

Use Git and Python 3.10 or newer. These commands run in a macOS or Linux shell.
If you already cloned this repository, start at the virtual environment step
from the repository root.

```bash
git clone https://github.com/bilalghalib/sourced-core.git
cd sourced-core
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m pip show sourced-core
python examples/mentor.py
```

On Windows with PowerShell, use `py -m venv .venv` and
`.venv\Scripts\Activate.ps1` for the two environment steps.

The [mentor example](examples/mentor.py) uses a fictional message and two
connections to a temporary SQLite file. It runs locally without a model or
API key. A correction marks two linked decisions stale. An unrelated fact
and a copy missing the dependency link both remain current.

## Install the package only

If you do not need the examples, run this from an active virtual environment with Git installed.

```bash
python -m pip install "git+https://github.com/bilalghalib/sourced-core.git"
sourced-core --help
```

## Use in another project

To install a specific revision, add this line to `requirements.txt`.
It pins a public commit of version 0.4.0. The checkout above follows the
default branch and may be newer.

```text
sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@b3811fc0020c499831713a8e1f282ce41568c7b8
```

Install with `python -m pip install -r requirements.txt`. The same dependency
works as a quoted string in the `dependencies` list of `pyproject.toml`.
See [CHANGELOG.md](CHANGELOG.md) before changing revisions.

## Work on the library

From the repository root with the virtual environment active, install the
editable package and test dependencies.

```bash
python -m pip install -e ".[test]"
python -m pytest -q tests
```

Do not copy `sourced_core/` files into another repo, and do not add this folder to `sys.path`.

## Notes

- `rapidfuzz` comes with the install and makes near-match quote checks fastest. Without it the library still
  works and returns the same results from a slower built-in path.
- Optional local judges: add `[local]` after the package name (`sourced-core[local] @ git+...`).
- Check the installed version: `python3 -m pip show sourced-core`.
