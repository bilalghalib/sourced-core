# Empirical Benchmarks Behind `sourced-core`

These measurements come from real transcripts, chat turns, and multimodal notes collected in November 2026 before locking the `sourced-core` design. They are a shortlist—every new project should run `sourced-core try --gold eval.jsonl` on its own 50-row gold set before trusting a judge.

## 1. Quote Grounding & Timestamp Accuracy (Grand Rapids Board Meeting, n = 41 quotes / 13,026 words)
- **Raw LLM export:** 35 exact, 1 capitalization-only (`normalised`), 2 stitched with `...` (split into 4 separate quotes by `sourced-core`), 3 reworded/stutter-edited (`near`, sent to a 3-row CSV review sheet taking ~25 seconds to clear).
- **Timestamp drift:** 9–20 exported timestamps were `> 2.0s` off (worst `10.44s`). Cutting directly from AssemblyAI word timings reduced drift `> 0.5s` to **0/43 (`0.00s`)**.
- **Edit resilience (header added + 40 `"uh"` fillers removed):** Raw `(start_char, end_char)` recovered **0/38 (0%)**; exact text + 32-char `before`/`after` context (`reanchor_quote`) recovered **38/38 (100%)**.

## 2. Verbatim Quote Embeddings vs. Guessed-Label Prefixes (n = 41 quotes, `bge-small`)
- Prepending guessed `"{theme} ({speaker_role}): "` before embedding collapsed clustering agreement to **ARI = 0.233**, flipped **44.7%** of top-3 nearest neighbors, and inflated same-theme neighbors from `54.5% → 73.2%`.
- **Rule:** Embed verbatim `quote.text` only; store embeddings as a disposable cache, never as source of truth.

## 3. Judge Shortlist on Real Spoken Turns (n = 44 spoken turns: 34 labeled + 10 empty)

| Judge | Found (/34) | Wrong Claims | Empty Left Alone (/10) | Speed / Turn | Cost / 1k Turns |
|---|---:|---:|---:|---:|---:|
| BGE cosine markers (baseline) | 4/34 (11.8%) | 12 | 9/10 | local | \$0.00 |
| Local 6-shot head on written seeds | 0/34 (0.0%) | 0 | 10/10 | 8 ms | \$0.00 |
| Clairic (typed field extractor) | 2/34 (5.9%) | 0 | 10/10 | ~490 ms | \$0.16 |
| Clef 27B (`τ = 0.80`, parallel noul) | 13/34 (38.2%) | **0** | **10/10** | 130 ms | \$0.209 |
| Clef 27B (`τ = 0.55`, parallel noul) | 23/34 (67.6%) | 6 | 9/10 | 130 ms | \$0.209 |
| `gemini-2.5-flash-lite` (numbered sentences) | 27/34 (79.4%) | 16 | 3/10 | 134 ms | \$0.027 |

*Caution:* Thresholds (`0.55`, `0.80`) were inspected on this 44-turn sample; `sourced-core try` fixes thresholds before scoring on a project's own 50-row `eval.jsonl`.

## 4. Five-Modality Shortlist vs. `openai/gpt-6.2-astra` (n = 20 items: handwritten sketch, Arabic+EN voice transcripts, board transcript, spoken turns, narratives)
- `google/gemini-3.8-flash` (`443 ms`, `\$0.79/1k`) and `xiaomi/mimo-v2.6-pro` (`\$0.55/1k`) matched `gpt-6.2-astra` (`\$8.20/1k`) **20/20 (100%)**.
- `cloudflare/clef-flash` (`62 ms`, `\$0.036/1k`) matched **12/12 (100%)** on English text questions (`93.8%` with Arabic; text-only).
- Raw `Qwen3-Embedding-0.6B` cosine scored **25%** vs. Astra — use embeddings for search/clustering, never as a judge.
