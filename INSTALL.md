# Installing sourced-core

sourced-core needs Python 3.10 or newer.

## Try it

```bash
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install sourced-core
sourced-core --help
```

If PyPI doesn't have it yet, or you want the newest work on `main`, install straight from GitHub (needs git):

```bash
python3 -m pip install "git+https://github.com/bilalghalib/sourced-core.git"
```
 Then paste the Friday example from the [README](README.md)
into a file and run it with `python3`.

## Depend on it from another repo

Pin an exact version, so the library only changes when you move it on purpose. Put one of these lines in
the dependency file (`requirements.txt`, or the `dependencies` list in `pyproject.toml`):

```
sourced-core==0.4.0
sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@v0.4.0
```

The tags are listed on the [tags page](https://github.com/bilalghalib/sourced-core/tags), and
[CHANGELOG.md](CHANGELOG.md) says what an app may need to change when it moves up.

## Work on the library itself

Clone it and install this checkout in editable mode, so changes show up at once:

```bash
git clone https://github.com/bilalghalib/sourced-core.git
cd sourced-core
python3 -m pip install -e ".[test]"
python3 -m pytest -q
```

Do not copy `sourced_core/` files into another repo, and do not add this folder to `sys.path`.

## Notes

- `rapidfuzz` comes with the install and makes near-match quote checks fastest. Without it the library still
  works and returns the same results from a slower built-in path.
- Optional local judges: add `[local]` after the package name (`sourced-core[local] @ git+...`).
- Check the installed version: `python3 -m pip show sourced-core`.
