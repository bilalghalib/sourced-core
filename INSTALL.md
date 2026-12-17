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

## Use in another project

To install a specific revision, add this line to `requirements.txt`.
It pins a public commit of version 0.4.0. The checkout above follows the
default branch and may be newer.

```text
sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@22baf78cd906b991757c090905724e9b9af4f4bc
```

Install with `python -m pip install -r requirements.txt`. The same dependency
works as a quoted string in the `dependencies` list of `pyproject.toml`.
For optional local judges, use `sourced-core[local]` in place of `sourced-core`.

## Work on the library

From the repository root with the virtual environment active, install the
editable package and test dependencies.

```bash
python -m pip install -e ".[test]"
python -m pytest -q tests
```
