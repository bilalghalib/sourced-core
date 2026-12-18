/**
 * TypeScript twin of `sourced_core.check` — held to the same `quote_check_cases.json` test suite.
 *
 * Five deterministic outcomes:
 *   1. `exact`      — verbatim substring (or collapsed whitespace only)
 *   2. `normalised` — 100% identical word sequence; only case, punctuation, or apostrophe style differed
 *   3. `stitched`   — `...` or `…` joining 2+ non-adjacent passages; split into 2+ cut quotes
 *   4. `near`       — added/dropped/substituted word (similarity >= nearFloor); cut from source with diff
 *   5. `not_found`  — similarity < nearFloor or empty; refused
 */

export type MatchKind = "exact" | "normalised" | "near";
export type MatchOutcome = "exact" | "normalised" | "stitched" | "near" | "not_found";

export interface WordTiming {
  text: string;
  start: number; // milliseconds (AssemblyAI) or seconds if <= 0? Pass ms from AssemblyAI
  end: number;
}

export interface CutQuote {
  start_char: number;
  end_char: number;
  text: string;
  before: string;
  after: string;
  start_sec: number | null;
  end_sec: number | null;
  match_kind: MatchKind;
  diff: string;
}

export interface QuoteCheckResult {
  outcome: MatchOutcome;
  quotes: CutQuote[];
  similarity: number;
  diff: string;
  proposed: string;
}

const CONTEXT_CHARS = 32;
const DEFAULT_NEAR_FLOOR = 0.75;
const ELLIPSIS_RE = /\s*(?:\.\.\.|…)\s*/;
// Marks that sit on a letter (Arabic harakat, accents typed separately) and invisible direction or joining
// marks stay inside the word, so a cut never drops them and a word is never split at them.
const IGNORABLE = "\u00ad\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff\u0640";
const INSIDE = `[\\p{L}\\p{N}\\p{M}${IGNORABLE}]`;
const WORD_RE = new RegExp(`[\\p{L}\\p{N}]${INSIDE}*(?:['’][\\p{L}\\p{N}]${INSIDE}*)*`, "gu");
const IGNORABLE_RE = new RegExp(`[${IGNORABLE}]`, "gu");
// Arabic tashkeel and Quranic reading marks: the same words with them or without. Hamza and madda marks stay.
const TASHKEEL_RE = /[\u0610-\u061a\u064b-\u0652\u0656-\u065f\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8\u06ea-\u06ed\u08d3-\u08e1\u08e3-\u08ff]/gu;
const NO_SPACE_SCRIPT_RE = /[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\u{20000}-\u{2fa1f}]/u;
const MAX_OCCURRENCES = 2000;

export interface TokenSpan {
  norm: string;
  start: number;
  end: number;
}

interface TimedSpan {
  cStart: number;
  cEnd: number;
  tStartSec: number;
  tEndSec: number;
}

export function tokenizeWithSpans(text: string): TokenSpan[] {
  const out: TokenSpan[] = [];
  for (const m of text.matchAll(WORD_RE)) {
    const raw = m[0];
    const norm = raw.replace(IGNORABLE_RE, "").replace(TASHKEEL_RE, "").toLowerCase().normalize("NFC").replace(/[^\p{L}\p{N}\p{M}]+/gu, "");
    if (norm && m.index !== undefined) {
      out.push({ norm, start: m.index, end: m.index + raw.length });
    }
  }
  return out;
}

/** Widen a span so it never starts or stops inside a word ("I can" is not a quote from "I cannot"). */
export function wholeWordSpan(text: string, start: number, end: number, tokens: TokenSpan[]): [number, number] {
  let s = start;
  let e = end;
  for (const t of tokens) {
    if (t.start >= end) break;
    if (t.start < start && start < t.end && !NO_SPACE_SCRIPT_RE.test(text.slice(start - 1, start + 2))) s = t.start;
    if (t.start < end && end < t.end && !NO_SPACE_SCRIPT_RE.test(text.slice(end - 1, end + 2))) e = t.end;
  }
  return [s, e];
}

export function similarity(a: string, b: string): number {
  if (a === b) return 1.0;
  if (!a.length || !b.length) return 0.0;
  // Indel similarity: (|a| + |b| - levenshtein_indel) / (|a| + |b|), matching rapidfuzz.fuzz.ratio
  const n = a.length;
  const m = b.length;
  let prev = new Uint16Array(m + 1);
  let curr = new Uint16Array(m + 1);
  for (let i = 1; i <= n; i++) {
    const ca = a.charCodeAt(i - 1);
    for (let j = 1; j <= m; j++) {
      curr[j] = ca === b.charCodeAt(j - 1) ? prev[j - 1] + 1 : Math.max(prev[j], curr[j - 1]);
    }
    const tmp = prev;
    prev = curr;
    curr = tmp;
    curr.fill(0);
  }
  const lcs = prev[m];
  return (2 * lcs) / (n + m);
}

function hydrateWordTimings(sourceText: string, words?: WordTiming[]): TimedSpan[] {
  if (!words || !words.length) return [];
  const mapped: TimedSpan[] = [];
  let cursor = 0;
  const lowerSrc = sourceText.toLowerCase();
  for (const w of words) {
    let idx = sourceText.indexOf(w.text, cursor);
    if (idx === -1) {
      idx = lowerSrc.indexOf(w.text.trim().toLowerCase(), cursor);
    }
    if (idx === -1) continue;
    const end = idx + w.text.length;
    mapped.push({ cStart: idx, cEnd: end, tStartSec: w.start / 1000, tEndSec: w.end / 1000 });
    cursor = end;
  }
  return mapped;
}

function buildCutQuote(
  sourceText: string,
  startChar: number,
  endChar: number,
  matchKind: MatchKind,
  diff: string,
  timedSpans: TimedSpan[]
): CutQuote {
  let startSec: number | null = null;
  let endSec: number | null = null;
  if (timedSpans.length) {
    const ov = timedSpans.filter((t) => t.cEnd > startChar && t.cStart < endChar);
    if (ov.length) {
      startSec = Math.round(ov[0].tStartSec * 1000) / 1000;
      endSec = Math.round(ov[ov.length - 1].tEndSec * 1000) / 1000;
    }
  }
  return {
    start_char: startChar,
    end_char: endChar,
    text: sourceText.slice(startChar, endChar),
    before: sourceText.slice(Math.max(0, startChar - CONTEXT_CHARS), startChar),
    after: sourceText.slice(endChar, endChar + CONTEXT_CHARS),
    start_sec: startSec,
    end_sec: endSec,
    match_kind: matchKind,
    diff,
  };
}

function checkSingleSpan(
  sourceText: string,
  proposed: string,
  srcTokens: TokenSpan[],
  timedSpans: TimedSpan[],
  nearFloor: number
): QuoteCheckResult {
  const clean = proposed.trim();
  if (!clean) return { outcome: "not_found", quotes: [], similarity: 0, diff: "", proposed };

  const hits: number[] = [];
  for (let idx = sourceText.indexOf(clean); idx !== -1 && hits.length < MAX_OCCURRENCES; idx = sourceText.indexOf(clean, idx + 1)) {
    hits.push(idx);
  }
  for (const idx of hits) {
    const [w0, w1] = wholeWordSpan(sourceText, idx, idx + clean.length, srcTokens);
    if (w0 === idx && w1 === idx + clean.length) {
      return {
        outcome: "exact",
        quotes: [buildCutQuote(sourceText, idx, idx + clean.length, "exact", "", timedSpans)],
        similarity: 1.0,
        diff: "",
        proposed,
      };
    }
  }
  if (hits.length) {
    const [w0, w1] = wholeWordSpan(sourceText, hits[0], hits[0] + clean.length, srcTokens);
    const actual = sourceText.slice(w0, w1);
    const diffStr = `proposed="${clean}" | source="${actual}"`;
    return {
      outcome: "near",
      quotes: [buildCutQuote(sourceText, w0, w1, "near", diffStr, timedSpans)],
      similarity: Math.round(similarity(clean, actual) * 10000) / 10000,
      diff: diffStr,
      proposed,
    };
  }

  const pToks = tokenizeWithSpans(clean).map((t) => t.norm);
  if (!pToks.length || !srcTokens.length) {
    return { outcome: "not_found", quotes: [], similarity: 0, diff: "", proposed };
  }
  const sWords = srcTokens.map((t) => t.norm);
  const plen = pToks.length;

  for (let i = 0; i <= sWords.length - plen; i++) {
    if (sWords[i] === pToks[0]) {
      let allMatch = true;
      for (let k = 1; k < plen; k++) {
        if (sWords[i + k] !== pToks[k]) {
          allMatch = false;
          break;
        }
      }
      if (allMatch) {
        const cStart = srcTokens[i].start;
        let cEnd = srcTokens[i + plen - 1].end;
        if (cEnd < sourceText.length && ".?!\"'".includes(sourceText[cEnd])) cEnd += 1;
        return {
          outcome: "normalised",
          quotes: [buildCutQuote(sourceText, cStart, cEnd, "normalised", "", timedSpans)],
          similarity: 1.0,
          diff: "",
          proposed,
        };
      }
    }
  }

  // Near match via bigram candidates + sliding window
  const candidates = new Set<number>();
  if (plen >= 2) {
    const bigrams = new Set<string>();
    for (let j = 0; j < plen - 1; j++) bigrams.add(`${pToks[j]}\u0000${pToks[j + 1]}`);
    for (let i = 0; i < sWords.length - 1; i++) {
      if (bigrams.has(`${sWords[i]}\u0000${sWords[i + 1]}`)) candidates.add(Math.max(0, i - 3));
    }
  }
  if (!candidates.size) {
    const pSet = new Set(pToks);
    for (let i = 0; i < sWords.length; i++) {
      if (pSet.has(sWords[i])) candidates.add(Math.max(0, i - 2));
    }
  }

  const pJoined = pToks.join(" ");
  let bestScore = 0;
  let bestSpan: [number, number] | null = null;

  for (const startI of Array.from(candidates).sort((a, b) => a - b)) {
    const maxEnd = Math.min(sWords.length, startI + Math.ceil(plen * 1.3) + 5);
    const minLen = Math.max(1, plen - 2);
    for (let sIdx = startI; sIdx < Math.min(maxEnd, startI + 5); sIdx++) {
      for (let len = minLen; len <= plen + 3 && sIdx + len <= maxEnd; len++) {
        const candStr = sWords.slice(sIdx, sIdx + len).join(" ");
        const sc = similarity(pJoined, candStr);
        if (sc > bestScore) {
          bestScore = sc;
          const cStart = srcTokens[sIdx].start;
          let cEnd = srcTokens[sIdx + len - 1].end;
          if (cEnd < sourceText.length && ".?!".includes(sourceText[cEnd])) cEnd += 1;
          bestSpan = [cStart, cEnd];
        }
      }
    }
  }

  if (bestSpan && bestScore >= nearFloor) {
    const actual = sourceText.slice(bestSpan[0], bestSpan[1]);
    const diffStr = `proposed="${clean}" | source="${actual}"`;
    return {
      outcome: "near",
      quotes: [buildCutQuote(sourceText, bestSpan[0], bestSpan[1], "near", diffStr, timedSpans)],
      similarity: Math.round(bestScore * 10000) / 10000,
      diff: diffStr,
      proposed,
    };
  }
  return { outcome: "not_found", quotes: [], similarity: Math.round(bestScore * 10000) / 10000, diff: "", proposed };
}

export function checkQuote(
  sourceText: string,
  proposed: string,
  words?: WordTiming[],
  nearFloor: number = DEFAULT_NEAR_FLOOR
): QuoteCheckResult {
  const clean = proposed.trim();
  if (!clean) return { outcome: "not_found", quotes: [], similarity: 0, diff: "", proposed };

  const srcTokens = tokenizeWithSpans(sourceText);
  const timedSpans = hydrateWordTimings(sourceText, words);

  if ((clean.includes("...") || clean.includes("…")) && !sourceText.includes(clean)) {
    const parts = clean.split(ELLIPSIS_RE).map((p) => p.trim()).filter(Boolean);
    if (parts.length >= 2) {
      const subs = parts.map((part) => checkSingleSpan(sourceText, part, srcTokens, timedSpans, nearFloor));
      if (subs.some((r) => r.outcome === "not_found")) {
        return { outcome: "not_found", quotes: [], similarity: 0, diff: "", proposed };
      }
      const allQuotes = subs.flatMap((r) => r.quotes);
      if (subs.some((r) => r.outcome === "near")) {
        return {
          outcome: "near",
          quotes: allQuotes,
          similarity: Math.min(...subs.map((r) => r.similarity)),
          diff: `[stitched+near] ${subs.map((r) => r.diff || r.quotes[0]?.text || "").join(" | ")}`,
          proposed,
        };
      }
      return {
        outcome: "stitched",
        quotes: allQuotes,
        similarity: 1.0,
        diff: `Split stitched quote into ${allQuotes.length} separate quotes.`,
        proposed,
      };
    }
  }

  return checkSingleSpan(sourceText, clean, srcTokens, timedSpans, nearFloor);
}
