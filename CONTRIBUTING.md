# Contributing to Sourced Core

Start with the [README](README.md), [Core and hosting](docs/core-and-hosting.md), and [privacy boundaries](docs/privacy.md). Changes should preserve the distinction between source material, proposed interpretations, attributed reviews, and permitted reuse.

## Set up a checkout

Use Python 3.10 or newer:

```bash
git clone https://github.com/bilalghalib/sourced-core.git
cd sourced-core
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
```

On Windows, activate with `.venv\Scripts\Activate.ps1` in PowerShell. Runtime dependencies are `pydantic`, `pyyaml`, and `rapidfuzz`; the test extra adds `pytest`. The optional local-model extra is not needed for the ordinary test suite or the demo.

## Run the checks

From the repository root:

```bash
python -m pytest -q tests
python -m examples.friday_demo
sourced-core try --gold examples/eval_traps.jsonl --judges keyword
```

Some integration tests require external application checkouts or transcript fixtures and are skipped when these are absent. A passing standalone run does not establish those external integrations. Keep skips visible when reporting results, and do not add private fixtures or machine-specific paths to make a public check pass.

For a focused change, run the relevant existing tests first. Add a regression test when behavior changes: useful cases include a missing passage after source replacement, a stale dependency after correction, a rejected disclosure, or an unauthorized review. Prose-only changes generally need link and example checks rather than new tests.

## Repository map

| Path | Responsibility |
|---|---|
| `sourced_core/models.py` | Source, quote, claim, review, use, and encounter records. |
| `sourced_core/check.py` | Wording matching and quote re-anchoring. |
| `sourced_core/store.py` | SQLite storage, resolved state, dependencies, and review/use rules. |
| `sourced_core/settings.py`, `step.py` | Frames and deterministic capability selection. |
| `sourced_core/ingest.py`, `judges.py`, `try_eval.py` | Import adapters, optional judges, and evaluation. |
| `sourced_core/cli.py`, `mcp_stdio.py`, `serve.py` | CLI, trusted stdio adapter, and local HTTP boundary. |
| `ts/sourced-quote-check.ts` | TypeScript quote-check implementation. |
| `tests/quote_check_cases.json` | Shared wording cases for checking the Python and TypeScript implementations. |
| `examples/friday_demo.py` | A real local Core lifecycle with synthetic data. |
| `docs/` | Static demo, generated artifacts, and architecture/privacy guides. |

## Update the demo

The lifecycle panel displays snapshots produced by the real Python library; the browser quote lab executes the TypeScript implementation. Preserve that distinction in the interface and documentation.

Regenerate the lifecycle replay after a relevant behavior or example change:

```bash
python -m examples.friday_demo --write-web docs/demo-data.js
python -m pytest -q tests/test_demo.py
```

`docs/quote-check.js` is generated from `ts/sourced-quote-check.ts`. Edit the TypeScript source rather than the generated copy. With a Node.js release that provides `node:module.stripTypeScriptTypes`, regenerate it from the repository root:

```bash
node --input-type=module <<'JS'
import { readFileSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
const source = readFileSync("ts/sourced-quote-check.ts", "utf8");
const header = "// Generated from ts/sourced-quote-check.ts with node:module stripTypeScriptTypes.\n"
  + "// Do not edit this generated twin by hand.\n";
writeFileSync("docs/quote-check.js", header + stripTypeScriptTypes(source, { mode: "strip" }));
JS
```

The TypeScript checker is a separately maintained implementation, not generated from Python. When changing matching behavior, compare both implementations against the shared cases and record which runtime checks you ran. The Python test suite alone does not establish that a changed browser build behaves identically.

Preview the documentation:

```bash
python -m http.server 8766 --directory docs
```

Open `http://localhost:8766`. Check the lifecycle controls, live quote edits, and a narrow viewport. The demo must use synthetic examples and should not require an account, model API, or access to personal records.

## Keep guarantees precise

- Quote matching checks the relationship to the supplied text; it does not certify truth.
- A recorded reviewer name is attribution. State which caller is trusted to supply it.
- `Use.scope` is a reuse record, not per-app read isolation.
- `step()` selects a capability. The host implements, authorizes, and executes it.
- Core does not provide end-to-end encryption or cloud synchronization.
- Changes to the current source text do not constitute a complete immutable source archive.

If behavior changes, update the relevant privacy and architecture text as well as examples. Describe planned interfaces as planned until executable compatibility checks demonstrate them.

## Propose a change

Use a branch and pull request. Explain the problem, the resulting behavior, the checks performed, and any change to stored data or access boundaries. Keep examples and fixtures synthetic or clearly authorized for publication. Avoid including records, app keys, review-page tokens, or signed-in URLs.

### Release and mirror coordination

The public source snapshot has been distributed through a release mirror. Before merging changes or publishing another mirror, maintainers need to identify the authoritative source and ensure accepted patches are included there; otherwise a later mirror may overwrite a public-repository fix. This repository does not establish a two-way synchronization process or a complete release-governance policy.

A release should identify its exact public source commit, exercise a clean install from that commit, regenerate affected demo assets, and report test results and skips. Document a tag or package-index release only after verifying that it exists. Keep one authoritative Core implementation and a deliberate publishing path rather than silently maintaining divergent copies.

## License

Contributions to this repository are covered by its [MIT license](LICENSE).
