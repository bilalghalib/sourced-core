// Generated from ts/sourced-quote-check.ts with node:module stripTypeScriptTypes.
// Do not edit this generated twin by hand.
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

                                                        
                                                                                      

                             
               
                                                                                         
              
 

                           
                     
                   
               
                 
                
                           
                         
                        
               
 

                                   
                        
                     
                     
               
                   
 

const CONTEXT_CHARS = 32;
const DEFAULT_NEAR_FLOOR = 0.75;
const ELLIPSIS_RE = /\s*(?:\.\.\.|…)\s*/;
const WORD_RE = /[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)*/gu;

                     
               
                
              
 

                     
                 
               
                    
                  
 

function tokenizeWithSpans(text        )              {
  const out              = [];
  for (const m of text.matchAll(WORD_RE)) {
    const raw = m[0];
    const norm = raw.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
    if (norm && m.index !== undefined) {
      out.push({ norm, start: m.index, end: m.index + raw.length });
    }
  }
  return out;
}

function similarity(a        , b        )         {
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

function hydrateWordTimings(sourceText        , words               )              {
  if (!words || !words.length) return [];
  const mapped              = [];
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
  sourceText        ,
  startChar        ,
  endChar        ,
  matchKind           ,
  diff        ,
  timedSpans             
)           {
  let startSec                = null;
  let endSec                = null;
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
  sourceText        ,
  proposed        ,
  srcTokens             ,
  timedSpans             ,
  nearFloor        
)                   {
  const clean = proposed.trim();
  if (!clean) return { outcome: "not_found", quotes: [], similarity: 0, diff: "", proposed };

  const idx = sourceText.indexOf(clean);
  if (idx !== -1) {
    return {
      outcome: "exact",
      quotes: [buildCutQuote(sourceText, idx, idx + clean.length, "exact", "", timedSpans)],
      similarity: 1.0,
      diff: "",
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
  const candidates = new Set        ();
  if (plen >= 2) {
    const bigrams = new Set        ();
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
  let bestSpan                          = null;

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
  sourceText        ,
  proposed        ,
  words               ,
  nearFloor         = DEFAULT_NEAR_FLOOR
)                   {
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
