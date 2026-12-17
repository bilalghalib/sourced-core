# Installing sourced-core

sourced-core is not on PyPI. You install it straight from this GitHub repository, and it needs Python 3.10
or newer and git.

## Try it

```bash
python3 -m venv .venv && . .venv/bin/activate
python3 -m pip install "git+https://github.com/bilalghalib/sourced-core.git"
sourced-core --help
```

That installs the newest version on `main`. Then paste the Friday example from the [README](README.md)
into a file and run it with `python3`.

## Depend on it from another repo

Pin an exact tag, so the library only changes when you move it on purpose. Put this line in the
dependency file (`requirements.txt`, or the `dependencies` list in `pyproject.toml`):

```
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
