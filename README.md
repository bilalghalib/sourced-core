# `sourced-core`

**A model of a person must never become the person.**

A mentor says, “I may leave Beirut this year.” The words are exact. Someone reads them as “Unavailable”
and takes the mentor off the list. The next sentence was “I could still mentor the team online.”

Sourced keeps the original words, who interpreted them, who reviewed that interpretation and what use they allowed.
You can contest the question itself. A correction flags decisions that cite the old reading, including decisions
that cite those decisions. Someone still has to fix any list that lost the link, and ask the mentor before booking them.

Made by [Bilal Ghalib](https://bilalghalib.com) at [Adab Studio](https://adab.studio). [Contact Bilal](mailto:bg@bilalghalib.com).

## Try it

Open [playground/index.html](playground/index.html) from a local checkout and choose **Try the mentoring example**.
The fictional example runs offline without a model. Look for the second list that missed the correction.
For a personal example, use made-up material. The browser profile holds the records for all its local names.

## Install

Python 3.10 or newer:

```bash
python3 -m pip install sourced-core
```

If PyPI doesn't have it yet, install straight from GitHub:

```bash
python3 -m pip install "git+https://github.com/bilalghalib/sourced-core.git"
```

To pin a version in another repo, or to work on the library, see [INSTALL.md](https://github.com/bilalghalib/sourced-core/blob/main/INSTALL.md).

## What is in it

- **Python** stores the record in one SQLite file. Tools that share that file resolve linked claims on each read.
- **[JavaScript](js/README.md)** keeps records in memory or browser storage, imports and exports the same v1 file,
  and lets two people offer, request and share a card. An offer exposes the name and topic. Anyone with the final
  link can read it. Names are self-reported and a withdrawal cannot recall a copy.
- **[WordPress](wordpress/sourced-quotes/readme.txt)** and the [page embed](js/examples/embed.html) report how a quotation
  matches its source. Deciding whether the interpretation follows remains a separate task.
- **[Hosted Sourced](https://sourced.adab.studio)** is separate from this local library.

## What a correction changes

```python
from tempfile import TemporaryDirectory
from pathlib import Path
from sourced_core import Claim, Source, Store

with TemporaryDirectory() as tmp:
    store = Store(Path(tmp) / "mentors.db")
    text = "I may leave Beirut this year. I could still mentor the team online."
    store.add_source(Source(id="note", kind="chat", text=text))
    quote = store.cut_quote("note", "I may leave Beirut this year.").quotes[0]
    guess = store.add_claim(Claim(label="availability", quotes=[quote.id], wording="Unavailable"))
    assert store.list_claims() == []
    store.review(guess.id, who="organiser", role="reviewer", decision="confirmed")
    plan = store.add_claim(Claim(label="roster", wording="Remove mentor", cites=[guess.id]))
    store.review(plan.id, who="organiser", role="reviewer", decision="confirmed")
    store.review(guess.id, who="mentor", role="person", decision="corrected",
                 corrected_value="Open to mentoring online")
    assert [c.standing_wording for c in store.list_claims()] == ["Open to mentoring online"]
    assert [c.standing_wording for c in store.stale_claims()] == ["Remove mentor"]
    store.conn.close()
```

The review history distinguishes the organiser's judgment from the mentor's reply. A local library records the
roles supplied by the caller. Applications must authenticate people and decide who has authority for each action.

Two more runnable versions, after cloning the repo: `python -m examples.friday_demo` (two tools sharing one record) and `python examples/mentor.py` (a fictional mentor who may leave Beirut: correcting one wrong reading flags the roster decision and the invitation plan built on it, leaves "Speaks Arabic" alone, and shows the one thing it can't catch, a copy saved without its link to the guess).

## Reproduce the checks

From the project root with Node 22.13 or newer, run `node --test js/test/exchange.test.ts`, then
`node js/build.mjs --check`. One case adds a qualification without changing the quoted sentence.
Releasing the earlier offer must fail. Another checks that opening a card creates an encounter and zero
claims about the recipient. These tests establish software behavior. Learning requires a separate observation.
See the [test instructions](js/README.md#tests) for Python, browser and WordPress checks.


---

## When to Use Existing Tools Instead (Fair Comparison)

Do **not** adopt `sourced-core` if a simpler single-app tool already fits your job:

| If your job is… | Use this first | When `sourced-core` earns its place |
|---|---|---|
| Approving what **one** assistant remembers about you | **Hermes Agent** (`/memory approval on`) | When exact source quotes must stay attached and a correction in Tool A must reach Tool B and drop stale plans. |
| Background reflection + asking before running a tool | **Letta Code** (`standard` / `strict` permissions) | When the tool needs to know *who* approved *which* interpretation, under *whose* frame aim, and whether it still holds. |
| Single-app recall with metadata filters | **Mem0** | When dependent plans/briefs (`cites`) must flip `stale` automatically on correction or withdrawal. |
| Temporal entity/episode graphs | **Graphiti** (keeps source episodes) | When zero-setup SQLite (no Neo4j/FalkorDB) and speaker/role-decoupled corrections govern reuse. |
| Full multi-coder qualitative workspace | **INCEpTION** or **NVivo** (or **LangExtract** for span highlighting) | When a lightweight CSV review sheet + exact audio `#t=` timestamps + cross-app speaker repair are enough. |

---

## Two Parsimonious Layers ("Ledger + Step")

1. **Layer 1 — The Ledger (`Store` + `Frame`):**
   - **Record tables** include `sources`, `quotes`, `claims`, `reviews`, `uses` and `encounters`.
   - **Quote cutter (`check_quote`):** `exact`, `normalised` (100% identical word sequence), `stitched` (`...` split into 2+ quotes), `near` (flagged with inline word diff `[-do not -> +don't+]`), `not_found` (refused).
   - **Three-way alignment:** `Frame(author, aim, default_move, labels)` makes the prompt author's aim explicit; `Claim.unanticipated=True` records corpus surprises (*"something else emerged"* in bulk VIA journals); `Review(decision="wrong_goal")` lets a participant redirect the aim itself.
   - *Bulk research projects (`Transcript Explorer`, `Erowid / VIA`) use Layer 1 and stop.*

2. **Layer 2 — Deterministic Capability Step (`step(frame, claims, capabilities)`):**
   - Pure ~60-line policy selector for interactive & agentic apps (`Cursive`, `Ropemate`, `Morning Desk`).
   - Picks **which move/capability is permitted on this turn** (e.g. `push_back` vs. `answer` worksheet) and its assumption basis (`confirmed` claim ID vs. `author_aim` vs. `none`) *before* an LLM writes smooth prose inside that move.

---

## Share One Local Record Across Claude Desktop, Cursor & CLI (`sourced-core mcp`)

No cloud server or Chrome extension needed—point any MCP client at a local SQLite file:

```json
{
  "mcpServers": {
    "sourced": {
      "command": "sourced-core",
      "args": ["mcp", "--db", "/Users/you/.sourced/record.db"]
    }
  }
}
```

Exposes `read_frame`, `list_claims`, `propose_claim`, and `record_review` over stdio.

## Keep One Record Always On (`sourced-core serve`)

`sourced-core mcp` runs only while a client launches it. `sourced-core serve` keeps one record reachable all the time on your own device, with the standard library only.

```bash
sourced-core serve                      # ~/.sourced/record.db on http://127.0.0.1:7687
sourced-core key add claude             # one key per app, printed once; --relay lets an app pass on your answers
sourced-core open                       # opens the review page, signed in
sourced-core key revoke claude
```

Three doors:

| Door | Address | For |
|---|---|---|
| In | `POST /mcp` (MCP over HTTP) and `POST /v1/<tool>` (plain JSON) | Apps and agents, with `Authorization: Bearer <key>` |
| Back | `/review` and `/claim/<claim_id>` | The person: confirm, correct, or reject |
| Card | `/.well-known/sourced.json` | Any app discovering what the server can do |

What the server enforces:

- **Only the person reviews.** `record_review` from an app is refused unless the person added that app with `--relay`; a relayed review records `person via <app>`.
- **Apps see only their own unreviewed guesses** (tagged `app:<name>`); everyone sees what stands.
- **Every call leaves a receipt** in the record (`receipts` table, shown at `/receipts`).
- **A reviewed claim is frozen.** `Store.add_claim` raises if a reviewed claim is saved again with different content.
- **The door is narrow.** It binds to `127.0.0.1`, refuses unknown `Host` names (`--allow-host` adds one, such as a Tailscale name), and the review page refuses posts from other sites.

`~/.sourced/` holds `record.db`, the page key (`token`), app key hashes (`apps.json`), this device's name (`device`, stamped on reviews), and `local.json` with the address while the server runs.

## Try a draft system prompt

With the Sourced API (hosted Sourced's server, not part of this package) running locally and its model provider configured, run the same walkthrough as Studio. Each reply is generated in a fresh conversation using your draft and one sample message. Your intent enters the second pass.

```bash
sourced-core check-prompt prompt.md > cold-read.json
sourced-core check-prompt prompt.md --read cold-read.json --intent intent.md --author Mira > revision.json
```

The first call sends only the draft. The second sends the draft, recorded replies, and the intent you wrote. Both use the model configured on the API at `http://127.0.0.1:8000`. Use `--api-base` to select a different server. The comparison returns `revised_prompt` and `frame_yaml`.

Save the exported YAML as `frame.yaml`. Supply the moves your app implements when it loads the frame.

```python
from sourced_core import CapabilitySpec, load_frame, step

# This frame declares push_back as its default and allows an answer redirect.
frame = load_frame("frame.yaml")
moves = [
    CapabilitySpec("coach.challenge", "push_back"),
    CapabilitySpec("coach.explain", "answer"),
]
first = step(frame, [], moves)
explanation = step(frame, [], moves, person_redirect_move="answer")
```

`allowed_redirects` holds the move names a person can choose instead of the default. An empty list permits none. With an explicit list, `step()` raises `ValueError` for a disallowed or unavailable redirect so the app can explain the options. Legacy frames that omit the field accept available moves and fall back to the saved aim or default when the host lacks the requested move.

The walkthrough command and redirect enforcement require version **0.3.0** or newer. Version 0.2.0 ignores the YAML field. See [INSTALL.md](https://github.com/bilalghalib/sourced-core/blob/main/INSTALL.md) for how to install it.

## Re-importing a source

Saving changed text under an existing source id (`add_source`, or any ingest command run again) is a new revision of that source. Quotes whose exact words are still there keep their id and move to where the words now sit. A quote whose words are gone keeps its record of what was said, but every claim resting on it reads as `stale`: it leaves `list_claims()`, shows up in `stale_claims()`, and cannot leave private scope. Cut a new quote from the new text and review it, or save the earlier text again, to make it stand.

## Install & Benchmark Judges (`sourced-core try`)

The gold file lives in this repo, so clone it first:

```bash
git clone https://github.com/bilalghalib/sourced-core.git && cd sourced-core
python3 -m pip install -e .   # other repos: see INSTALL.md
sourced-core try --gold examples/eval_traps.jsonl --judges keyword
```

See [BENCHMARKS.md](https://github.com/bilalghalib/sourced-core/blob/main/BENCHMARKS.md) for measurements on real transcripts, spoken turns, and negation traps.
