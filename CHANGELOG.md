# Changes

Versions follow `0.MINOR.PATCH`. A new MINOR can change behaviour, and this file says how. A new PATCH
only fixes. Apps pin an exact tag, for example
`sourced-core @ git+https://github.com/bilalghalib/sourced-core.git@v0.4.0`, and move up on purpose.

## Unreleased

### Fixed

- The near-match search could widen a span past the last word of a short source when the proposed quote was long and scrambled, and raise `IndexError` (or, at the start of the source, cut from the wrong place). Each widening step now counts from the matched span. Found when a Parliaments room stopped mid-round.

## 0.5.0 (18 Dec 2026)

Nothing an app pinned to 0.4.0 has to change.

### Exchange and import safeguards

- Older pending offers need to be created again. A change in source text, review or use invalidates
  a pending offer even when the excerpt stays the same. The local revision stays with the sender.
- The exchange requires separate claim wording and a public topic. Receipt records `opened`, which can
  happen in the background. Existing encounter history is preserved.
- Both importers reject blank corrections, confirmations carrying replacement text and non-private
  use of a claim with no quote or citation.
- The playground lets people challenge the question and keeps scripted approvals out of personal offers.

### Added

- `Store.export_record()` and `Store.import_record()`: the whole record as one plain file (`sourced-record`
  version 1). `import_record` needs an empty record and checks every row on the way in.
- A JavaScript library in `js/` with the same record rules, for the browser. It reads and writes the same
  record file. `tests/record_rule_cases.json` holds the rules both libraries are tested against.
- A both-say-yes handshake between two records (`js/src/sourced-exchange.ts`): an offer carries a topic and
  none of the words, and the words travel only after the other person asks and the first says yes.
- A question and its board (`makeQuestion`, `makeBoard`): people who answer the same question can say they are
  open to hearing from each other. The board lists names and carries none of the answers.
- `playground/index.html`: one page to try all of it, alone or as two people, with nothing sent anywhere. It opens with a
  five-step example: evidence, a reading, a yes, a correction, and what the correction puts out of date.
- `js/dist/sourced-embed.js`: one script tag that checks the quotes on a web page against their sources.
- `wordpress/sourced-quotes/`: a small WordPress plugin around that script.

## 0.4.0 (15 Dec 2026)

The result of a hostile review of 0.3.0. A record file made by 0.3.0 opens as it is; the new columns
and rules are added the first time 0.4.0 opens it.

### What an app may need to change

- `Store.review(decision="confirmed", corrected_value=...)` raises. Send `corrected` when there are words.
- A "confirmed" after a "corrected" keeps the corrected wording.
- A quote that starts or stops inside a word ("I can" from "I cannot") is `near`, not `exact`.
- Arabic that differs only in tashkeel is `normalised`, where it was `not_found`.
- `set_use` raises on a withdrawn claim until the person reviews it again.
- Plain SQL that edits or deletes a review, or a reviewed claim, fails.
- `import_review_sheet` imports every row or none, and raises `ValueError` naming the bad rows.
- An exported review sheet starts with a byte-order mark: read it as `utf-8-sig`. Cells that would run
  as a formula start with an apostrophe.
- Through `sourced-core serve`: an app cannot replace the text of a source it did not save (403), reads
  only the encounters it recorded unless its key was made with `--encounters`, and has its own name
  stamped on the encounters it records.

### Fixed

- A cut no longer drops the last mark of a vowelled Arabic word or of an accent typed as a separate mark.
- The same accented text typed composed or decomposed is the same words.
- Invisible direction and joining marks and the tatweel no longer split a word.
- A quote is not re-anchored inside another word when its source is re-imported.
- A source holding a NUL character keeps its quotes.
- A plan cannot avoid going stale through its `made_at`; the store keeps its own counter.
- A claim cannot cite itself, and a record that already holds such a circle still reads.
- Long chains of summaries resolve quickly.
- A review landing while a claim is being saved cannot be overwritten.
- Saving the same source text again keeps its speakers, timings and origin.
- Review sheets saved by Excel import (byte-order mark; `;` or tab between cells), and a correction with
  no decision is kept as a correction.
- On the review page, typing a correction and pressing Enter records the correction.
- `list_claims`, `say_aloud` and the review card show whether a claim affirms or denies.
- `say_aloud` no longer shows another app's unreviewed guess once it is stale.
- Review links work for claim ids with a colon.
- Malformed calls get an error reply, and one bad line no longer ends `sourced-core mcp`.

## 0.3.0

Encounter Protocol, ingest, serve; re-imported sources re-anchor or retire their quotes.
