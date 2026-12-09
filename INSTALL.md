# Installing sourced-core

There is one way for another repo to depend on this library. Put this line in its dependency file
(`requirements.txt`, or the `dependencies` list in `pyproject.toml`):

```
sourced-core @ git+https://github.com/bilalghalib/sourced.git@sourced-core-v0.3.0#subdirectory=packages/sourced-core
```

For local work, install this checkout in editable mode so changes here show up at once:

```bash
python3 -m pip install -e ~/Projects/scripts/Sourced/packages/sourced-core
```

Do not copy `sourced_core/` files into another repo, and do not add this folder to `sys.path`.

- Python 3.10 or newer.
- `rapidfuzz` comes with the install and makes near-match quote checks fastest. Without it the library still
  works and returns the same results from a slower built-in path.
- Optional local judges: add `[local]` after the package name (`sourced-core[local] @ git+...`).
- Check the installed version: `python3 -m pip show sourced-core` should report `0.3.0`.
