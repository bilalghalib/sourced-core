# sourced-core

A small local library for projects that work with what people said. One SQLite file, one settings file, no server.

## The eight words

| Word | Means |
|---|---|
| `source` | What someone said or wrote, kept whole (`text`, `transcript`, or `chat`) |
| `quote` | A piece cut from a source, with characters, 32-char surroundings, and optional seconds or message id |
| `frame` | The fixed list of labels for a project (`pick: one` or `pick: many`) |
| `label` | One line of a frame, written as a path (e.g. `community.public-comment` or `speaker.role`) |
| `claim` | "This quote affirms or denies this label" (or a summary citing earlier claims) |
| `judge` | Whatever proposes claims (`judge(source, frame) -> list[ProposedClaim]`) |
| `review` | A named human's add-only decision (`confirmed`, `corrected`, `not_true`) |
| `use` | Where a claim may go (`private`, `project`, `public`) |

## Claim states

- `guessed` — proposed from a quote; nobody has reviewed it yet.
- `confirmed` / `corrected` / `not_true` — decided by a named human review.
- `assumed` — has no quote and cites no claims; kept visible, never counted as evidence.

## Install

```bash
pip install -e packages/sourced-core
# or from git:
pip install "sourced-core @ git+https://github.com/bilalghalib/sourced#subdirectory=packages/sourced-core"
```
