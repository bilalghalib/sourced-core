# Install Sourced Core

Sourced Core requires **Python 3.10 or newer**. These instructions use the public [`bilalghalib/sourced-core`](https://github.com/bilalghalib/sourced-core) repository. They do not depend on access to another repository, a package-index publication, or a release tag.

## Develop or try the demo

```bash
git clone https://github.com/bilalghalib/sourced-core.git
cd sourced-core
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m examples.friday_demo
```

For PowerShell on Windows, use `.venv\Scripts\Activate.ps1` instead of `source .venv/bin/activate`.

An editable install uses the files in your checkout, so changes to Python source take effect without reinstalling. The demo uses temporary synthetic data and needs no model API or account. See [CONTRIBUTING.md](CONTRIBUTING.md) to install test dependencies and work on the documentation.

## Depend on a reproducible public commit

For an application that consumes Core, install the verified public source commit used by these 0.3.0 instructions:

```bash
python -m pip install "sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@38d33edde244330a4d6b8c9cf5e282879ede2feb"
```

Git must be installed for this command. In `requirements.txt`, use the same dependency without shell quotes:

```text
sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@38d33edde244330a4d6b8c9cf5e282879ede2feb
```

Or add that string to your application's `pyproject.toml` dependencies. A full commit hash pins the Core source; it does not lock transitive dependency versions. Use your application's lockfile or constraints if the entire environment must be reproducible. Upgrade the pin deliberately after reviewing and testing a later commit.

The pinned snapshot provides the library behavior documented here. New demo and documentation files in later revisions are obtained by cloning the current repository. This guide makes no claim that version 0.3.0 is published to PyPI or available under a particular Git tag.

## Dependencies and optional extras

| Install | What it adds |
|---|---|
| Core | `pydantic`, `pyyaml`, and `rapidfuzz`, as declared in `pyproject.toml`. |
| `python -m pip install -e ".[test]"` | `pytest` for development. |
| `python -m pip install -e ".[local]"` | Optional `numpy` and `sentence-transformers` dependencies. |

An extra can also be used with a commit pin, for example `sourced-core[local] @ git+https://github.com/bilalghalib/sourced-core.git@38d33edde244330a4d6b8c9cf5e282879ede2feb`.

The quote checker has a slower built-in fallback when `rapidfuzz` is unavailable; a normal package install includes it. Installing the local extra does not silently select a judge or make externally configured model calls local.

## Check the installation

```bash
python -m pip show sourced-core
sourced-core --help
python -c "from sourced_core import Store, check_quote; print('Core imports successfully')"
```

The current package metadata reports `0.3.0`. To update an existing environment to a different source commit, rerun the pinned install command with the desired hash.

If an MCP client cannot find `sourced-core`, configure the absolute path to the executable inside your virtual environment. For example, on macOS or Linux it is `<checkout>/.venv/bin/sourced-core`; on Windows it is usually `<checkout>/.venv/Scripts/sourced-core.exe`.

Use package installation rather than copying the `sourced_core/` directory into another application. That keeps the implementation and dependency version visible and reviewable.
