# `sourced-core`

**Keep exact words. Let a machine propose. Record who agreed. Track where it may go.**

`sourced-core` is a small (~900-line), zero-server, MIT-licensed Python library backed by **one SQLite file**. Every local project can import it and share the same exact quotes, the same answer to *"what stands right now"*, and the same append-only human reviews—without standing up a server.

For multi-app consent, OAuth capability grants, and per-read access receipts across apps, use hosted Sourced at **sourcedstudio.com**.

## The Eight Words & Five States
- **Words:** `source`, `quote`, `frame`, `label`, `claim`, `judge`, `review`, `use`
- **States:** `guessed` · `confirmed` · `corrected` · `not_true` · `assumed` *(no quote behind it—visible, never counted as evidence)*

## Six Enforced Rules
1. **Every quote is cut, never typed by a model.** If proposed text isn't in `source.text`, there is no quote.
2. **Characters are always stored** (+ `start_sec`/`end_sec` for audio/video, `message_id` for chats, and 32 chars `before`/`after` for re-anchoring across transcript edits).
3. **Stitched (`...`) quotes split into 2+ quotes; `near` matches go to a CSV review sheet with an inline diff.**
4. **Reviews are strictly append-only.** Nothing in `quotes` or `claims` is overwritten.
5. **Speakers stay separate from quotes** (`speaker.*` claims), so fixing a speaker never corrupts the words.
6. **Judges only ever read raw `Source` text—never summaries.** Summaries cite claim IDs (`cites`) and flip `stale = True` on read if any cited claim is corrected or withdrawn.

## Quickstart (5 Minutes)

```bash
pip install "sourced-core @ git+https://github.com/bilalghalib/sourced-core.git"
```

```python
from sourced_core import Claim, Source, Store

store = Store("./project.db")
src = store.add_source(Source(id="mtg-1", kind="transcript", text="We can go over the hour if we choose to do so."))

# Cut exact characters from the source (never trust model-typed strings)
res = store.cut_quote("mtg-1", "we can go over the hour")
q = res.quotes[0]  # "We can go over the hour" (match_kind="normalised")

# Propose a claim & a separate speaker guess
c = store.add_claim(Claim(label="policy.public_comment", quotes=[q.id], confidence=0.85, judge="llm"))
spk = store.add_speaker_claim(q.id, "Board Chair")

# Append-only human review & permitted use
store.review(c.id, who="bilal", role="researcher", decision="confirmed")
store.set_use(c.id, scope="project", who="bilal")
```

## Measure Judges Before Trusting Them (`sourced-core try`)

No judge ships as a silent default. Score candidate judges on your own 50-row `eval.jsonl` (ranked by fewest **wrong claims** first):

```bash
sourced-core try --gold examples/eval_traps.jsonl --judges keyword
```

See [BENCHMARKS.md](./BENCHMARKS.md) for our measured shortlist across real transcripts, spoken turns, negation traps, and multimodal notes.

## Storage & Embeddings
- **Local (`sourced-core`):** Single SQLite file (`sourced.db`) — zero Docker, zero daemon, opens identically across apps. Embeddings belong in a disposable cache table (or optional `sqlite-vec`), computed strictly on verbatim `quote.text`.
- **Hosted (`sourcedstudio.com`):** PostgreSQL + `pgvector` for multi-app consent, grants, and per-read access receipts.
