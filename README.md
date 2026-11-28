# `sourced-core`

**Keep exact words. Make aims explicit. Let humans confirm or redirect. Drop stale plans automatically.**

`sourced-core` is a small (~1,050-line), zero-server, MIT-licensed Python library backed by **one SQLite file** (plus a ~220-line zero-dependency TypeScript quote-check twin). Two tools on the same computer can open one `sourced.db` file—directly or via `sourced-core mcp`—so a correction you make in one tool immediately updates the next and invalidates downstream plans built on the old guess.

For cross-device/cloud sharing, OAuth capability grants, pairwise IDs, and per-read access receipts, use hosted Sourced at **sourcedstudio.com**.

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

## Try a draft system prompt

With the Sourced API running locally and its model provider configured, run the same walkthrough as Studio. Each reply is generated in a fresh conversation using your draft and one sample message. Your intent enters the second pass.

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

The walkthrough command and redirect enforcement require the **0.3 development version** in this checkout (`0.3.0.dev0`). Version 0.2.0 ignores the YAML field. From this package directory, run `uv pip install -e .` in your project environment to try the exported policy.

## Install & Benchmark Judges (`sourced-core try`)

```bash
pip install "sourced-core @ git+https://github.com/bilalghalib/sourced-core.git"
sourced-core try --gold examples/eval_traps.jsonl --judges keyword
```

See [BENCHMARKS.md](./BENCHMARKS.md) for measurements on real transcripts, spoken turns, and negation traps.
