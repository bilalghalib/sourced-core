# `sourced-core`

**Keep exact words. Make aims explicit. Let humans confirm or redirect. Drop stale plans automatically.**

Made by [Bilal Ghalib](https://bilalghalib.com) at [Adab Studio](https://adab.studio). Contact: [bg@bilalghalib.com](mailto:bg@bilalghalib.com).

`sourced-core` is a small (about 3,500 lines), zero-server, MIT-licensed Python library backed by **one SQLite file** (plus a ~320-line zero-dependency TypeScript quote-check twin in `ts/`). Two tools on the same computer can open one `sourced.db` file—directly or via `sourced-core mcp`—so a correction you make in one tool immediately updates the next and invalidates downstream plans built on the old guess.

For cross-device/cloud sharing, OAuth capability grants, pairwise IDs, and per-read access receipts, use hosted Sourced at **[sourced.adab.studio](https://sourced.adab.studio)**.

---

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

---

## Before vs. After (The "Friday Mistake")

You say in Tool A: **`"I can meet Friday this week."`**
A background pass guesses **`"Fridays work for me"`** and drafts a recurring plan **`"Book Fridays"`**.

```python
from sourced_core import Claim, Source, Store

store = Store("./record.db")
src = store.add_source(Source(id="chat-1", kind="chat", text="I can meet Friday this week."))
quote = store.cut_quote("chat-1", "I can meet Friday this week.").quotes[0]

guess = store.add_claim(Claim(label="availability", quotes=[quote.id], wording="Fridays work for me", judge="llm"))

# 1. Unreviewed guesses stay quarantined: default reads are empty, and public/project sharing is refused
assert store.list_claims() == []
# store.set_use(guess.id, "public", who="app")  # -> ValueError: unreviewed guess cannot leave private scope

# 2. You correct it once -> "This Friday only"
store.review(guess.id, who="bilal", role="person", decision="confirmed")
plan = store.add_claim(Claim(label="plan.calendar", wording="Book Fridays", cites=[guess.id]))
store.review(plan.id, who="bilal", role="person", decision="confirmed")

store.review(guess.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")

# 3. Tool B reads tomorrow: sees "This Friday only" + exact quote, and "Book Fridays" automatically drops out as stale!
assert [c.standing_wording for c in store.list_claims()] == ["This Friday only"]
assert [c.standing_wording for c in store.stale_claims()] == ["Book Fridays"]
```

Two more runnable versions, after cloning the repo: `python -m examples.friday_demo` (two tools sharing one record) and `python examples/mentor.py` (a fictional mentor who may leave Beirut: correcting one wrong reading flags the roster decision and the invitation plan built on it, leaves "Speaks Arabic" alone, and shows the one thing it can't catch, a copy saved without its link to the guess).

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
   - **5 SQLite tables:** `sources`, `quotes`, `claims`, `reviews`, `uses`.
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
