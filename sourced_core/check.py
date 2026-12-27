"""Quote check and cross-modal cutter.

Boundary rules (deterministic):
  1. `exact`      — `proposed.strip()` appears verbatim in `source.text` (or collapsed whitespace only).
  2. `normalised` — Every word token matches a contiguous run of `source.text` 100% word-for-word in order;
                    only casing, punctuation, or apostrophe style (`'` vs `’`) differed. Expanded or
                    contracted word counts (`don't` vs `do not`) are NOT normalised — they become `near`.
  3. `stitched`   — `proposed` joins 2+ non-adjacent passages with `...` or `…`. Split into 2+ cut Quotes.
  4. `near`       — Added, dropped, or substituted word with similarity >= `near_floor` (0.75). Cut from
                    `source.text` with an explicit word diff for the review sheet.
  5. `not_found`  — Similarity < `near_floor` or empty. Returns no quotes.
"""

from __future__ import annotations

import bisect
import difflib
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

from .models import MatchKind, MatchOutcome, Quote, Source

try:
    from rapidfuzz import fuzz as _rf_fuzz
except ImportError:  # pragma: no cover
    _rf_fuzz = None

CONTEXT_CHARS = 32
DEFAULT_NEAR_FLOOR = 0.75
_ELLIPSIS_RE = re.compile(r"\s*(?:\.\.\.|…)\s*")

# Characters that sit on or inside a word without being letters themselves. Python's `\w` leaves them
# out, which used to split a vowelled Arabic word at every haraka and drop an accent typed as a
# separate mark from the end of a cut.
_MARKS = "".join(
    re.escape(chr(c)) for c in range(sys.maxunicode + 1) if unicodedata.category(chr(c)).startswith("M")
)
# Invisible direction and joining marks (WhatsApp exports are full of them), the soft hyphen, and the
# Arabic tatweel, which only stretches a word on the page.
_IGNORABLE = "\u00ad\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2060\u2066\u2067\u2068\u2069\ufeff\u0640"
_INSIDE = rf"(?:[^\W_]|[{_MARKS}{re.escape(_IGNORABLE)}])"
_WORD_RE = re.compile(rf"[^\W_]{_INSIDE}*(?:['’][^\W_]{_INSIDE}*)*", re.UNICODE)
_IGNORABLE_RE = re.compile(f"[{re.escape(_IGNORABLE)}]")
# Arabic tashkeel and Quranic reading marks: the same words whether written with them or without
# (Bilal, 10 Dec 2026). Hamza and madda marks stay, since they change the letter.
_TASHKEEL_RE = re.compile("[\u0610-\u061a\u064b-\u0652\u0656-\u065f\u0670\u06d6-\u06dc\u06df-\u06e4\u06e7\u06e8\u06ea-\u06ed\u08d3-\u08e1\u08e3-\u08ff]")
_NOT_WORD_RE = re.compile(rf"(?:(?![{_MARKS}])[\W_])+", re.UNICODE)
_MAX_OCCURRENCES = 2000


@dataclass(frozen=True)
class CheckResult:
    outcome: MatchOutcome
    quotes: list[Quote] = field(default_factory=list)
    similarity: float = 0.0
    diff: str = ""
    proposed: str = ""


def _tokenize_with_spans(text: str) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    for m in _WORD_RE.finditer(text):
        norm = _norm_word(m.group(0))
        if norm:
            out.append((norm, m.start(), m.end()))
    return out


def _norm_word(raw: str) -> str:
    """Fold case, typing differences and Arabic tashkeel. Other marks stay: an accent can change the word."""
    folded = unicodedata.normalize("NFC", _TASHKEEL_RE.sub("", _IGNORABLE_RE.sub("", raw)).lower())
    return _NOT_WORD_RE.sub("", folded)


def _writes_without_spaces(ch: str) -> bool:
    """Scripts that run words together (Chinese, Japanese, Thai, Lao, Khmer, Burmese): any place is a fair cut."""
    o = ord(ch)
    return (
        0x0E00 <= o <= 0x0EFF or 0x1000 <= o <= 0x109F or 0x1780 <= o <= 0x17FF
        or 0x3040 <= o <= 0x30FF or 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF or 0x20000 <= o <= 0x2FA1F
    )


def _splits_a_word(text: str, pos: int, tokens: list[tuple[str, int, int]], starts: list[int]) -> Optional[tuple[int, int]]:
    """The word that a cut at `pos` would split, as `(start, end)`, or None when `pos` falls between words."""
    i = bisect.bisect_right(starts, pos) - 1
    if i < 0:
        return None
    _, t0, t1 = tokens[i]
    if not (t0 < pos < t1):
        return None
    if _writes_without_spaces(text[pos - 1]) or _writes_without_spaces(text[pos]):
        return None
    return t0, t1


def _whole_word_span(
    text: str, start: int, end: int, tokens: list[tuple[str, int, int]], starts: list[int]
) -> tuple[int, int]:
    """Widen `(start, end)` so it never begins or ends inside a word. Unchanged when it already sits on word edges."""
    head, tail = _splits_a_word(text, start, tokens, starts), _splits_a_word(text, end, tokens, starts)
    return (head[0] if head else start, tail[1] if tail else end)


def _lcs_len(a: str, b: str) -> int:
    """Longest common subsequence length, bit-parallel (one big-int step per character of `a`)."""
    masks: dict[str, int] = {}
    for i, ch in enumerate(b):
        masks[ch] = masks.get(ch, 0) | (1 << i)
    full = (1 << len(b)) - 1
    row = full
    for ch in a:
        hit = row & masks.get(ch, 0)
        row = ((row + hit) | (row - hit)) & full
    return len(b) - row.bit_count()


def _similarity(a: str, b: str) -> float:
    """Indel similarity `2 * LCS / (|a| + |b|)`: the same number from rapidfuzz, from the fallback, and from the TS twin."""
    if _rf_fuzz is not None:
        return float(_rf_fuzz.ratio(a, b)) / 100.0
    total = len(a) + len(b)
    if not total:
        return 1.0
    # Same arithmetic order as rapidfuzz (1 - distance/total, scaled to 100 and back) so both paths agree to the last bit.
    return (1.0 - (total - 2 * _lcs_len(a, b)) / total) * 100.0 / 100.0


def _word_diff(proposed: str, actual: str) -> str:
    p_words, a_words = proposed.split(), actual.split()
    parts: list[str] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, p_words, a_words, autojunk=False).get_opcodes():
        if tag == "equal":
            parts.extend(a_words[j1:j2])
        elif tag == "delete":
            parts.append("[-" + " ".join(p_words[i1:i2]) + "-]")
        elif tag == "insert":
            parts.append("[+" + " ".join(a_words[j1:j2]) + "+]")
        elif tag == "replace":
            parts.append("[-" + " ".join(p_words[i1:i2]) + " -> +" + " ".join(a_words[j1:j2]) + "+]")
    return " ".join(parts)


def _hydrate_char_timings(source: Source) -> list[tuple[int, int, float, float, bool]]:
    """Map each WordTiming onto `(char_start, char_end, start_sec, end_sec, is_multiword_segment)`."""
    if not source.timings:
        return []
    mapped: list[tuple[int, int, float, float, bool]] = []
    cursor, src = 0, source.text
    for w in source.timings:
        is_seg = " " in w.text.strip()
        if w.char_start is not None and w.char_end is not None:
            mapped.append((w.char_start, w.char_end, w.start_sec, w.end_sec, is_seg))
            cursor = max(cursor, w.char_end)
            continue
        idx = src.find(w.text, cursor)
        if idx == -1:
            clean = w.text.strip()
            idx = src.lower().find(clean.lower(), cursor)
        if idx == -1:
            continue
        end = idx + len(w.text)
        mapped.append((idx, end, w.start_sec, w.end_sec, is_seg))
        cursor = end
    return mapped


def _hydrate_messages(source: Source) -> list[tuple[int, int, str]]:
    mapped: list[tuple[int, int, str]] = []
    cursor = 0
    for m in source.messages:
        if m.char_start is not None and m.char_end is not None:
            mapped.append((m.char_start, m.char_end, m.id))
            cursor = max(cursor, m.char_end)
            continue
        idx = source.text.find(m.text, cursor)
        if idx != -1:
            mapped.append((idx, idx + len(m.text), m.id))
            cursor = idx + len(m.text)
    return mapped


def _build_cut_quote(
    source: Source,
    start_char: int,
    end_char: int,
    match_kind: MatchKind,
    diff: str,
    timed_spans: list[tuple[int, int, float, float, bool]],
    msg_spans: list[tuple[int, int, str]],
) -> Quote:
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    if timed_spans:
        ov = [t for t in timed_spans if t[1] > start_char and t[0] < end_char]
        if ov:
            f_c0, f_c1, f_t0, f_t1, f_seg = ov[0]
            l_c0, l_c1, l_t0, l_t1, l_seg = ov[-1]
            s_val = f_t0 + (f_t1 - f_t0) * max(0.0, (start_char - f_c0) / max(1, f_c1 - f_c0)) if f_seg else f_t0
            e_val = l_t0 + (l_t1 - l_t0) * min(1.0, (end_char - l_c0) / max(1, l_c1 - l_c0)) if l_seg else l_t1
            start_sec, end_sec = round(s_val, 3), round(max(s_val, e_val), 3)

    msg_id = next((m[2] for m in msg_spans if m[1] > start_char and m[0] < end_char), None)
    return Quote(
        source=source.id,
        start_char=start_char,
        end_char=end_char,
        text=source.text[start_char:end_char],
        before=source.text[max(0, start_char - CONTEXT_CHARS) : start_char],
        after=source.text[end_char : end_char + CONTEXT_CHARS],
        start_sec=start_sec,
        end_sec=end_sec,
        message_id=msg_id,
        match_kind=match_kind,
        diff=diff,
    )


def _check_single_span(
    source: Source,
    proposed: str,
    src_tokens: list[tuple[str, int, int]],
    timed_spans: list[tuple[int, int, float, float, bool]],
    msg_spans: list[tuple[int, int, str]],
    near_floor: float,
) -> CheckResult:
    clean = proposed.strip()
    if not clean:
        return CheckResult(outcome="not_found", proposed=proposed)

    # A verbatim hit only counts as `exact` when it does not start or stop inside a word: "I can" is not
    # a quote from "I cannot", and "legal" is not a quote from "illegal".
    starts = [t[1] for t in src_tokens]
    hits: list[tuple[int, int]] = []
    idx = source.text.find(clean)
    while idx != -1 and len(hits) < _MAX_OCCURRENCES:
        hits.append((idx, idx + len(clean)))
        idx = source.text.find(clean, idx + 1)
    if not hits:
        ws_re = re.compile(r"\s+".join(re.escape(part) for part in clean.split()))
        for m_ws in ws_re.finditer(source.text):
            hits.append((m_ws.start(), m_ws.end()))
            if len(hits) >= _MAX_OCCURRENCES:
                break
    for h0, h1 in hits:
        if _whole_word_span(source.text, h0, h1, src_tokens, starts) == (h0, h1):
            q = _build_cut_quote(source, h0, h1, "exact", "", timed_spans, msg_spans)
            return CheckResult(outcome="exact", quotes=[q], similarity=1.0, proposed=proposed)
    if hits:
        w0, w1 = _whole_word_span(source.text, hits[0][0], hits[0][1], src_tokens, starts)
        actual = source.text[w0:w1]
        diff_str = _word_diff(clean, actual)
        q = _build_cut_quote(source, w0, w1, "near", diff_str, timed_spans, msg_spans)
        return CheckResult(outcome="near", quotes=[q], similarity=round(_similarity(clean, actual), 4), diff=diff_str, proposed=proposed)

    p_toks = [t for t, _, _ in _tokenize_with_spans(clean)]
    if not p_toks or not src_tokens:
        return CheckResult(outcome="not_found", proposed=proposed)

    s_words = [t for t, _, _ in src_tokens]
    plen, first_w = len(p_toks), p_toks[0]
    for i in range(len(s_words) - plen + 1):
        if s_words[i] == first_w and s_words[i : i + plen] == p_toks:
            c_start, c_end = src_tokens[i][1], src_tokens[i + plen - 1][2]
            if c_end < len(source.text) and source.text[c_end] in ".?!\"'":
                c_end += 1
            q = _build_cut_quote(source, c_start, c_end, "normalised", "", timed_spans, msg_spans)
            return CheckResult(outcome="normalised", quotes=[q], similarity=1.0, proposed=proposed)

    candidates: set[int] = set()
    if plen >= 2:
        bigrams = {tuple(p_toks[j : j + 2]) for j in range(plen - 1)}
        candidates = {max(0, i - 3) for i in range(len(s_words) - 1) if (s_words[i], s_words[i + 1]) in bigrams}
    if not candidates:
        p_set = set(p_toks)
        candidates = {max(0, i - 2) for i, w in enumerate(s_words) if w in p_set}

    best_score, best_span, p_joined = 0.0, None, " ".join(p_toks)
    span_scores: dict[tuple[int, int], float] = {}  # neighbouring candidates keep landing on the same word span

    def span_score(first: int, last: int) -> float:
        key = (first, last)
        if key not in span_scores:
            span_scores[key] = _similarity(p_joined, " ".join(s_words[first : last + 1]))
        return span_scores[key]

    for start_i in sorted(candidates):
        win_words = s_words[start_i : min(len(s_words), start_i + int(plen * 1.3) + 5)]
        blocks = [b for b in difflib.SequenceMatcher(None, p_toks, win_words, autojunk=False).get_matching_blocks() if b.size > 0]
        if not blocks:
            continue
        s_idx, e_idx = start_i + blocks[0].b, start_i + blocks[-1].b + blocks[-1].size - 1
        score = span_score(s_idx, e_idx)
        # Each step counts from the span the matching blocks gave, not from the span
        # chosen so far: adding a step to an already-widened edge ran past the source.
        base_s = s_idx
        for step_l in range(1, min(blocks[0].a, base_s) + 1):
            sc_l = span_score(base_s - step_l, e_idx)
            if sc_l > score:
                s_idx, score = base_s - step_l, sc_l
        base_e = e_idx
        rem_r = plen - (blocks[-1].a + blocks[-1].size)
        for step_r in range(1, min(max(0, rem_r), len(s_words) - 1 - base_e) + 1):
            sc_r = span_score(s_idx, base_e + step_r)
            if sc_r > score:
                e_idx, score = base_e + step_r, sc_r
        if score > best_score:
            c_start, c_end = src_tokens[s_idx][1], src_tokens[e_idx][2]
            if c_end < len(source.text) and source.text[c_end] in ".?!":
                c_end += 1
            best_score, best_span = score, (c_start, c_end)

    if best_span is not None and best_score >= near_floor:
        diff_str = _word_diff(clean, source.text[best_span[0] : best_span[1]])
        q = _build_cut_quote(source, best_span[0], best_span[1], "near", diff_str, timed_spans, msg_spans)
        return CheckResult(outcome="near", quotes=[q], similarity=round(best_score, 4), diff=diff_str, proposed=proposed)

    return CheckResult(outcome="not_found", similarity=round(best_score, 4), proposed=proposed)


def check_quote(source: Source, proposed: str, *, near_floor: float = DEFAULT_NEAR_FLOOR) -> CheckResult:
    """Locate `proposed` inside `source`, cutting characters exclusively from `source.text`."""
    clean = proposed.strip()
    if not clean:
        return CheckResult(outcome="not_found", proposed=proposed)

    src_tokens = _tokenize_with_spans(source.text)
    timed_spans = _hydrate_char_timings(source)
    msg_spans = _hydrate_messages(source)

    if ("..." in clean or "…" in clean) and clean not in source.text:
        parts = [p.strip() for p in _ELLIPSIS_RE.split(clean) if p.strip()]
        if len(parts) >= 2:
            subs = [_check_single_span(source, part, src_tokens, timed_spans, msg_spans, near_floor) for part in parts]
            if any(r.outcome == "not_found" for r in subs):
                return CheckResult(outcome="not_found", proposed=proposed)
            all_quotes = [q for r in subs for q in r.quotes]
            if any(r.outcome == "near" for r in subs):
                diffs = " | ".join(r.diff or r.quotes[0].text for r in subs)
                return CheckResult("near", all_quotes, min(r.similarity for r in subs), f"[stitched+near] {diffs}", proposed)
            return CheckResult("stitched", all_quotes, 1.0, f"Split stitched quote into {len(all_quotes)} separate quotes.", proposed)

    return _check_single_span(source, clean, src_tokens, timed_spans, msg_spans, near_floor)


def reanchor_quote(quote: Quote, updated_source: Source, *, near_floor: float = 0.85) -> Optional[Quote]:
    """Re-find `quote` in an edited source revision using exact text + 32-char before/after context."""
    txt = updated_source.text
    timed_spans, msg_spans = _hydrate_char_timings(updated_source), _hydrate_messages(updated_source)
    tokens = _tokenize_with_spans(txt)
    starts = [t[1] for t in tokens]
    matches: list[tuple[float, int]] = []
    found_any = False
    pos = txt.find(quote.text)
    while pos != -1:
        found_any = True
        end = pos + len(quote.text)
        # "no" has not survived in a source that now says "know".
        if _whole_word_span(txt, pos, end, tokens, starts) == (pos, end):
            b_s = _similarity(quote.before, txt[max(0, pos - CONTEXT_CHARS) : pos]) if quote.before else 1.0
            a_s = _similarity(quote.after, txt[end : end + CONTEXT_CHARS]) if quote.after else 1.0
            matches.append((0.5 * (b_s + a_s), pos))
        pos = txt.find(quote.text, pos + 1)
    if matches:
        best_pos = max(matches, key=lambda x: x[0])[1]
        return _build_cut_quote(updated_source, best_pos, best_pos + len(quote.text), quote.match_kind, quote.diff, timed_spans, msg_spans)
    if found_any:
        return None
    res = check_quote(updated_source, quote.text, near_floor=near_floor)
    return res.quotes[0] if res.quotes else None
