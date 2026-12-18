/**
 * The Sourced record in JavaScript: the same rules as `sourced_core.Store` in Python, kept in memory and
 * saved through a small storage adapter (the browser's localStorage, or anything with load and save).
 *
 *   1. A quote is cut from its source, never typed.
 *   2. A claim is a guess until a person reviews it.
 *   3. Reviews are only ever added. A reviewed claim cannot be rewritten.
 *   4. A yes after a correction keeps the corrected words.
 *   5. What rests on a claim that was corrected, rejected or withdrawn reads as stale.
 *   6. A withdrawn claim stays withdrawn until the person reviews it again.
 *   7. Meeting something is not knowing it: an encounter never becomes a claim.
 *
 * `exportRecord()` gives the `sourced-record` version 1 shape that Python's `Store.export_record()` gives,
 * so a record moves between a browser and a SQLite file. Positions in that shape count whole characters
 * (code points), as Python does. Both libraries are held to `tests/record_rule_cases.json`.
 *
 * Not here (Python only): judges, ingest, review sheets, the HTTP server and the say-aloud mirror.
 */

import { checkQuote, similarity, tokenizeWithSpans, wholeWordSpan } from "../../ts/sourced-quote-check.ts";
import type { MatchKind, MatchOutcome, TokenSpan } from "../../ts/sourced-quote-check.ts";

export const RECORD_FORMAT = "sourced-record";
export const RECORD_VERSION = 1;

export type SourceKind = "text" | "transcript" | "chat";
export type Polarity = "affirms" | "denies";
export type Decision = "confirmed" | "corrected" | "not_true" | "wrong_goal";
export type ClaimState = "guessed" | "confirmed" | "corrected" | "not_true" | "wrong_goal" | "assumed";
export type UseScope = "private" | "project" | "public";
export type EncounterThingKind = "source" | "representation";

const SOURCE_KINDS = ["text", "transcript", "chat"];
const POLARITIES = ["affirms", "denies"];
const USE_SCOPES = ["private", "project", "public"];
const MATCH_KINDS = ["exact", "normalised", "near"];
const ENCOUNTER_THING_KINDS = ["source", "representation"];
const ENCOUNTER_ACTS = ["opened", "heard", "read", "replayed", "slowed", "skipped", "stopped", "asked", "answered_check", "restated", "kept"];
const QUOTE_CONTEXT_CHARS = 32;

export interface TimingItem {
  text: string;
  start_sec: number;
  end_sec: number;
  char_start?: number | null;
  char_end?: number | null;
}

export interface MessageItem {
  id: string;
  text: string;
  who?: string;
  char_start?: number | null;
  char_end?: number | null;
}

export interface Source {
  id: string;
  sha256: string;
  kind: SourceKind;
  text: string;
  origin: string;
  timings: TimingItem[];
  messages: MessageItem[];
  saved_by: string;
}

export interface Quote {
  id: string;
  source: string;
  start_char: number;
  end_char: number;
  text: string;
  before: string;
  after: string;
  start_sec: number | null;
  end_sec: number | null;
  message_id: string | null;
  match_kind: MatchKind;
  diff: string;
}

export interface Claim {
  id: string;
  label: string;
  polarity: Polarity;
  quotes: string[];
  wording: string;
  cites: string[];
  unanticipated: boolean;
  confidence: number;
  reason: string;
  judge: string;
  made_at: string;
  after_review_seq: number | null;
}

export interface Review {
  seq: number;
  id: string;
  claim: string;
  who: string;
  role: string;
  decision: Decision;
  corrected_value: string | null;
  when: string;
  device: string;
}

export interface Use {
  seq: number;
  id: string;
  claim: string;
  scope: UseScope;
  who: string;
  when: string;
  withdrawn_when: string | null;
  after_review_seq: number | null;
}

export interface Encounter {
  seq: number;
  id: string;
  who: string;
  app: string;
  thing: string;
  thing_is: EncounterThingKind;
  maker: string;
  beside: string;
  axis: string;
  axis_author: string;
  act: string;
  when: string;
}

export interface StandingClaim {
  claim: Claim;
  state: ClaimState;
  standing_wording: string;
  standing_label: string;
  latest_review: Review | null;
  stale: boolean;
  use_scope: UseScope;
  withdrawn: boolean;
  resolved_quotes: Quote[];
}

export interface StandingEncounter {
  encounter: Encounter;
  pass_number: number;
  is_first_sight: boolean;
  gap_seconds: number | null;
  faded: boolean;
}

export interface CutResult {
  outcome: MatchOutcome;
  quotes: Quote[];
  similarity: number;
  diff: string;
  proposed: string;
}

export interface RecordFile {
  format: string;
  version: number;
  exported_at: string;
  sources: Source[];
  quotes: Quote[];
  claims: Claim[];
  reviews: Review[];
  uses: Use[];
  encounters: Encounter[];
}

/** Where a record is kept between visits. `load` returns the saved text or null; `save` replaces it. */
export interface RecordStorage {
  load(): string | null;
  save(text: string): void;
}

export interface RecordOptions {
  storage?: RecordStorage;
  /** Stamped on reviews, so records from two devices can be told apart later. */
  device?: string;
  /** The clock, for tests. */
  now?: () => Date;
}

/** A refusal: the record's rules do not allow what was asked. */
export class SourcedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SourcedError";
  }
}

/** Keeps the record only for as long as the page (or process) lives. */
export function memoryStorage(initial: string | null = null): RecordStorage {
  let text = initial;
  return { load: () => text, save: (next) => { text = next; } };
}

/** Keeps the record in the browser's localStorage under `key`. Nothing leaves the browser. */
export function browserStorage(key: string = "sourced-record"): RecordStorage {
  const store = (globalThis as any).localStorage;
  if (!store) throw new SourcedError("This environment has no localStorage. Pass another storage.");
  return { load: () => store.getItem(key), save: (text) => store.setItem(key, text) };
}

// ---- small tools ------------------------------------------------------------------------------------------

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be,
  0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa,
  0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85,
  0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
  0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f,
  0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

/** SHA-256 of a string's UTF-8 bytes, as hex. Done here and not with crypto.subtle so that it needs no await. */
export function sha256Hex(text: string): string {
  const bytes = new TextEncoder().encode(text);
  const bitLen = bytes.length * 8;
  const padded = new Uint8Array((((bytes.length + 9 + 63) >> 6) << 6));
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(padded.length - 8, Math.floor(bitLen / 0x100000000));
  view.setUint32(padded.length - 4, bitLen >>> 0);
  const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  const w = new Uint32Array(64);
  const rotr = (x: number, n: number) => (x >>> n) | (x << (32 - n));
  for (let off = 0; off < padded.length; off += 64) {
    for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
    for (let i = 16; i < 64; i++) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, hh] = h;
    for (let i = 0; i < 64; i++) {
      const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const t1 = (hh + s1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
      const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const t2 = (s0 + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
  }
  return Array.from(h, (x) => x.toString(16).padStart(8, "0")).join("");
}

const SURROGATE_RE = /[\ud800-\udfff]/;

/**
 * JavaScript counts a string in 16-bit units, so an emoji is two; Python counts it as one character.
 * The record keeps Python's count. These two turn one count into the other for a given text.
 */
function unitsToChars(text: string, units: number): number {
  if (!SURROGATE_RE.test(text)) return units;
  let chars = 0;
  for (let i = 0; i < units && i < text.length; chars++) i += text.codePointAt(i)! > 0xffff ? 2 : 1;
  return chars;
}

function charsToUnits(text: string, chars: number): number {
  if (!SURROGATE_RE.test(text)) return Math.min(chars, text.length);
  let i = 0;
  for (let n = 0; n < chars && i < text.length; n++) i += text.codePointAt(i)! > 0xffff ? 2 : 1;
  return i;
}

function sliceChars(text: string, start: number, end: number): string {
  return text.slice(charsToUnits(text, start), charsToUnits(text, end));
}

/** The last `count` whole characters before a position given in 16-bit units, and the first `count` after one. */
function charsBefore(text: string, units: number, count: number): string {
  let i = units;
  for (let n = 0; n < count && i > 0; n++) {
    i -= 1;
    if (i > 0 && text.charCodeAt(i) >= 0xdc00 && text.charCodeAt(i) <= 0xdfff && text.charCodeAt(i - 1) >= 0xd800 && text.charCodeAt(i - 1) <= 0xdbff) i -= 1;
  }
  return text.slice(i, units);
}

function charsAfter(text: string, units: number, count: number): string {
  let i = units;
  for (let n = 0; n < count && i < text.length; n++) i += text.codePointAt(i)! > 0xffff ? 2 : 1;
  return text.slice(units, i);
}

export function randomHex(length: number): string {
  const bytes = new Uint8Array(Math.ceil(length / 2));
  globalThis.crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("").slice(0, length);
}

function parseTime(stamp: string | null | undefined): number | null {
  if (!stamp) return null;
  // A time with no zone is read as UTC, as the Python library reads it.
  const zoned = /(?:[zZ]|[+-]\d\d:?\d\d)$/.test(stamp) ? stamp : stamp + "Z";
  const ms = Date.parse(zoned);
  return Number.isNaN(ms) ? null : ms;
}

function round3(x: number): number {
  return Math.round(x * 1000) / 1000;
}

export function normalizeDecision(raw: string): Decision {
  const cleaned = String(raw).trim().toLowerCase().replace(/-/g, "_").replace(/ /g, "_");
  if (["not_true", "false", "reject", "rejected"].includes(cleaned)) return "not_true";
  if (["confirm", "confirmed", "yes", "keep"].includes(cleaned)) return "confirmed";
  if (["correct", "corrected", "edit"].includes(cleaned)) return "corrected";
  if (["wrong_goal", "redirect", "contest", "contested"].includes(cleaned)) return "wrong_goal";
  throw new SourcedError(`Unknown review decision: "${raw}". Expected confirmed, corrected, not_true, or wrong_goal.`);
}

function checkReviewWords(norm: Decision, words: string | null): void {
  if (words != null && typeof words !== "string") throw new SourcedError("A review correction must be text.");
  if (norm === "corrected" && !words?.trim()) throw new SourcedError("A 'corrected' review requires a non-empty corrected value.");
  if (norm === "confirmed" && words?.trim()) {
    // Saving both would keep the guess standing and quietly drop the person's own words.
    throw new SourcedError("A 'confirmed' review cannot carry a corrected value. Send 'corrected' to put those words in place of the guess.");
  }
}

function need(value: unknown, what: string): string {
  if (typeof value !== "string" || !value) throw new SourcedError(`${what} must not be empty.`);
  return value;
}

function oneOf<T extends string>(value: unknown, allowed: string[], what: string): T {
  if (typeof value !== "string" || !allowed.includes(value)) throw new SourcedError(`${what} must be one of ${allowed.join(", ")}; got "${value}".`);
  return value as T;
}

function sameList(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

function copy<T>(value: T): T {
  return value === null || value === undefined ? value : JSON.parse(JSON.stringify(value));
}

interface TimedSpan { c0: number; c1: number; t0: number; t1: number; seg: boolean }
interface MessageSpan { c0: number; c1: number; id: string }

/** Where each timed word sits in the text, in 16-bit units. Follows `_hydrate_char_timings` in Python. */
function timedSpans(source: Source): TimedSpan[] {
  const out: TimedSpan[] = [];
  let cursor = 0;
  const src = source.text;
  for (const w of source.timings) {
    const seg = w.text.trim().includes(" ");
    if (w.char_start != null && w.char_end != null) {
      const c0 = charsToUnits(src, w.char_start);
      const c1 = charsToUnits(src, w.char_end);
      out.push({ c0, c1, t0: w.start_sec, t1: w.end_sec, seg });
      cursor = Math.max(cursor, c1);
      continue;
    }
    let idx = src.indexOf(w.text, cursor);
    if (idx === -1) idx = src.toLowerCase().indexOf(w.text.trim().toLowerCase(), cursor);
    if (idx === -1) continue;
    const end = idx + w.text.length;
    out.push({ c0: idx, c1: end, t0: w.start_sec, t1: w.end_sec, seg });
    cursor = end;
  }
  return out;
}

function messageSpans(source: Source): MessageSpan[] {
  const out: MessageSpan[] = [];
  let cursor = 0;
  for (const m of source.messages) {
    if (m.char_start != null && m.char_end != null) {
      const c1 = charsToUnits(source.text, m.char_end);
      out.push({ c0: charsToUnits(source.text, m.char_start), c1, id: m.id });
      cursor = Math.max(cursor, c1);
      continue;
    }
    const idx = source.text.indexOf(m.text, cursor);
    if (idx !== -1) {
      out.push({ c0: idx, c1: idx + m.text.length, id: m.id });
      cursor = idx + m.text.length;
    }
  }
  return out;
}

/** Build a quote from a span of the source given in 16-bit units. The words come from the source text only. */
function buildQuote(source: Source, start: number, end: number, kind: MatchKind, diff: string, timed: TimedSpan[], msgs: MessageSpan[]): Quote {
  let startSec: number | null = null;
  let endSec: number | null = null;
  const over = timed.filter((t) => t.c1 > start && t.c0 < end);
  if (over.length) {
    const f = over[0];
    const l = over[over.length - 1];
    const s = f.seg ? f.t0 + (f.t1 - f.t0) * Math.max(0, (start - f.c0) / Math.max(1, f.c1 - f.c0)) : f.t0;
    const e = l.seg ? l.t0 + (l.t1 - l.t0) * Math.min(1, (end - l.c0) / Math.max(1, l.c1 - l.c0)) : l.t1;
    startSec = round3(s);
    endSec = round3(Math.max(s, e));
  }
  const msg = msgs.find((m) => m.c1 > start && m.c0 < end);
  const text = source.text.slice(start, end);
  const startChar = unitsToChars(source.text, start);
  const endChar = unitsToChars(source.text, end);
  return {
    id: "q_" + sha256Hex(`${source.id}:${startChar}:${endChar}:${text}:${kind}:${diff}`).slice(0, 16),
    source: source.id,
    start_char: startChar,
    end_char: endChar,
    text,
    before: charsBefore(source.text, start, QUOTE_CONTEXT_CHARS),
    after: charsAfter(source.text, end, QUOTE_CONTEXT_CHARS),
    start_sec: startSec,
    end_sec: endSec,
    message_id: msg ? msg.id : null,
    match_kind: kind,
    diff,
  };
}

// ---- the record -------------------------------------------------------------------------------------------

export class SourcedRecord {
  #sources = new Map<string, Source>();
  #quotes = new Map<string, Quote>();
  #claims = new Map<string, Claim>();
  #reviews: Review[] = [];
  #uses: Use[] = [];
  #encounters: Encounter[] = [];
  #storage: RecordStorage | null;
  #now: () => Date;
  device: string;

  constructor(options: RecordOptions = {}) {
    this.#storage = options.storage ?? null;
    this.#now = options.now ?? (() => new Date());
    this.device = options.device ?? "";
    const saved = this.#storage ? this.#storage.load() : null;
    if (saved) {
      let data: unknown;
      try {
        data = JSON.parse(saved);
      } catch {
        throw new SourcedError("The saved record is not readable JSON. It was left as it is.");
      }
      this.#load(data);
    }
  }

  /** A record holding what an exported file holds. */
  static fromRecord(data: unknown, options: RecordOptions = {}): SourcedRecord {
    const record = new SourcedRecord({ ...options, storage: undefined });
    record.#load(data);
    record.#storage = options.storage ?? null;
    record.#persist();
    return record;
  }

  #stamp(): string {
    return this.#now().toISOString().slice(0, 19) + "+00:00";
  }

  #persist(): void {
    if (this.#storage) this.#storage.save(JSON.stringify(this.exportRecord()));
  }

  #lastReviewSeq(): number {
    return this.#reviews.length ? this.#reviews[this.#reviews.length - 1].seq : 0;
  }

  // -- sources and quotes --

  /**
   * Save a source. Saving changed text under an existing id is a new revision of that source: quotes whose
   * exact words are still there as whole words move with them, and a quote whose words are gone keeps its
   * record of what was said while every claim resting on it reads as stale.
   */
  addSource(input: { id: string; text: string; kind?: SourceKind; origin?: string; timings?: TimingItem[]; messages?: MessageItem[] }, options: { savedBy?: string } = {}): Source {
    need(input.id, "source.id");
    if (typeof input.text !== "string" || !input.text) throw new SourcedError("source.text must not be empty.");
    const source: Source = {
      id: input.id,
      sha256: sha256Hex(input.text),
      kind: oneOf<SourceKind>(input.kind ?? "text", SOURCE_KINDS, "source.kind"),
      text: input.text,
      origin: input.origin ?? "",
      timings: copy(input.timings ?? []),
      messages: copy(input.messages ?? []),
      saved_by: options.savedBy ?? "",
    };
    const old = this.#sources.get(source.id);
    const moved: Quote[] = [];
    if (old) {
      source.saved_by = old.saved_by;
      if (old.sha256 === source.sha256) {
        // The same words saved again: keep what is already known about them unless this save brings its own.
        if (!source.timings.length) source.timings = old.timings;
        if (!source.messages.length) source.messages = old.messages;
        if (!source.origin) source.origin = old.origin;
      } else {
        const tokens = tokenizeWithSpans(source.text);
        const timed = timedSpans(source);
        const msgs = messageSpans(source);
        for (const q of this.#quotes.values()) {
          if (q.source !== source.id) continue;
          const at = this.#reanchor(q, source, tokens);
          if (at !== null) moved.push({ ...buildQuote(source, at, at + q.text.length, q.match_kind, q.diff, timed, msgs), id: q.id });
        }
      }
    }
    this.#sources.set(source.id, source);
    for (const q of moved) this.#quotes.set(q.id, q);
    this.#persist();
    return copy(source);
  }

  /** Where a quote's exact words now sit in a changed source, as whole words, or null. Best match by context. */
  #reanchor(quote: Quote, source: Source, tokens: TokenSpan[]): number | null {
    const txt = source.text;
    let best: number | null = null;
    let bestScore = -1;
    for (let pos = txt.indexOf(quote.text); pos !== -1; pos = txt.indexOf(quote.text, pos + 1)) {
      const end = pos + quote.text.length;
      const [w0, w1] = wholeWordSpan(txt, pos, end, tokens);
      if (w0 !== pos || w1 !== end) continue; // "no" has not survived in a source that now says "know"
      const b = quote.before ? similarity(quote.before, charsBefore(txt, pos, QUOTE_CONTEXT_CHARS)) : 1;
      const a = quote.after ? similarity(quote.after, charsAfter(txt, end, QUOTE_CONTEXT_CHARS)) : 1;
      const score = 0.5 * (b + a);
      if (score > bestScore) {
        bestScore = score;
        best = pos;
      }
    }
    return best;
  }

  getSource(sourceId: string): Source | null {
    return copy(this.#sources.get(sourceId) ?? null);
  }

  listSources(): Source[] {
    return copy([...this.#sources.values()]);
  }

  /** Check proposed words against a source and keep the quotes that were cut. Nothing is kept for `not_found`. */
  cutQuote(sourceId: string, proposed: string, options: { nearFloor?: number } = {}): CutResult {
    const src = this.#sources.get(sourceId);
    if (!src) throw new SourcedError(`Unknown source: "${sourceId}"`);
    const res = checkQuote(src.text, proposed, undefined, options.nearFloor ?? 0.75);
    const timed = timedSpans(src);
    const msgs = messageSpans(src);
    const quotes = res.quotes.map((q) => buildQuote(src, q.start_char, q.end_char, q.match_kind, q.diff, timed, msgs));
    for (const q of quotes) this.#quotes.set(q.id, q);
    if (quotes.length) this.#persist();
    return { outcome: res.outcome, quotes: copy(quotes), similarity: res.similarity, diff: res.diff, proposed };
  }

  getQuote(quoteId: string): Quote | null {
    return copy(this.#quotes.get(quoteId) ?? null);
  }

  /** Rule 1 at read time: the quote's words still sit at its place in the stored source. */
  quoteInSource(quote: { source: string; start_char: number; end_char: number; text: string }): boolean {
    const src = this.#sources.get(quote.source);
    return !!src && sliceChars(src.text, quote.start_char, quote.end_char) === quote.text;
  }

  // -- claims --

  #restsOn(startIds: string[], target: string): boolean {
    const seen = new Set<string>();
    const todo = [...startIds];
    while (todo.length) {
      const id = todo.pop()!;
      if (id === target) return true;
      if (seen.has(id)) continue;
      seen.add(id);
      const claim = this.#claims.get(id);
      if (claim) todo.push(...claim.cites);
    }
    return false;
  }

  addClaim(input: Partial<Claim> & { label: string }): Claim {
    need(input.label, "claim.label");
    const confidence = input.confidence ?? 0;
    if (typeof confidence !== "number" || !(confidence >= 0 && confidence <= 1)) throw new SourcedError("claim.confidence must be between 0 and 1.");
    const claim: Claim = {
      id: input.id || "c_" + randomHex(12),
      label: input.label,
      polarity: oneOf<Polarity>(input.polarity ?? "affirms", POLARITIES, "claim.polarity"),
      quotes: [...(input.quotes ?? [])],
      wording: input.wording ?? "",
      cites: [...(input.cites ?? [])],
      unanticipated: !!input.unanticipated,
      confidence,
      reason: input.reason ?? "",
      judge: input.judge ?? "",
      made_at: input.made_at || this.#stamp(),
      after_review_seq: this.#lastReviewSeq(),
    };
    for (const qid of claim.quotes) if (!this.#quotes.has(qid)) throw new SourcedError(`Claim references unknown quote "${qid}"`);
    for (const cid of claim.cites) if (!this.#claims.has(cid)) throw new SourcedError(`Summary claim cites unknown claim "${cid}"`);
    if (this.#restsOn(claim.cites, claim.id)) throw new SourcedError(`Claim "${claim.id}" cannot cite itself, directly or through the claims it cites.`);
    const existing = this.#claims.get(claim.id);
    if (existing && this.#reviews.some((r) => r.claim === claim.id)) {
      // A reviewed claim is frozen: the person's answer was about these exact words.
      const same = existing.label === claim.label && existing.polarity === claim.polarity && sameList(existing.quotes, claim.quotes) &&
        existing.wording === claim.wording && sameList(existing.cites, claim.cites) && existing.unanticipated === claim.unanticipated &&
        existing.confidence === claim.confidence && existing.reason === claim.reason && existing.judge === claim.judge;
      if (same) return copy(existing);
      throw new SourcedError(`Claim "${claim.id}" has been reviewed and cannot be rewritten. Record a correction, or add a new claim under a new id.`);
    }
    this.#claims.set(claim.id, claim); // a Map keeps a re-saved claim at its first place, as the SQLite row does
    this.#persist();
    return copy(claim);
  }

  getClaim(claimId: string): Claim | null {
    return copy(this.#claims.get(claimId) ?? null);
  }

  // -- reviews and uses --

  /** Add a person's decision on a claim. Reviews are only ever added. */
  review(claimId: string, who: string, role: string, decision: string, correctedValue: string | null = null): Review {
    if (!this.#claims.has(claimId)) throw new SourcedError(`Unknown claim: "${claimId}"`);
    need(who, "review.who");
    need(role, "review.role");
    const norm = normalizeDecision(decision);
    const words = correctedValue && correctedValue.trim() ? correctedValue.trim() : null;
    checkReviewWords(norm, words);
    const rev: Review = {
      seq: this.#lastReviewSeq() + 1, id: "r_" + randomHex(12), claim: claimId, who, role, decision: norm,
      corrected_value: words, when: this.#stamp(), device: this.device,
    };
    this.#reviews.push(rev);
    this.#persist();
    return copy(rev);
  }

  listReviews(claimId: string): Review[] {
    return copy(this.#reviews.filter((r) => r.claim === claimId));
  }

  /** Say where a claim may go. Only a reviewed claim that still stands may leave private scope. */
  setUse(claimId: string, scope: UseScope, who: string): Use {
    oneOf<UseScope>(scope, USE_SCOPES, "use.scope");
    need(who, "use.who");
    const resolved = this.resolveClaim(claimId);
    if (resolved.withdrawn) throw new SourcedError(`Claim "${claimId}" was withdrawn. It stays withdrawn until the person reviews it again.`);
    if (scope !== "private") {
      if (resolved.state !== "confirmed" && resolved.state !== "corrected") {
        throw new SourcedError(`Cannot set scope "${scope}" on claim "${claimId}" in state "${resolved.state}": only confirmed or corrected claims may leave private scope.`);
      }
      if (resolved.stale) throw new SourcedError(`Cannot set scope "${scope}" on stale claim "${claimId}": review it again after the change upstream.`);
      if (!resolved.claim.quotes.length && !resolved.claim.cites.length) {
        throw new SourcedError(`Cannot set scope "${scope}" on claim "${claimId}": it has no quote and cites nothing.`);
      }
    }
    const use: Use = { seq: this.#uses.length + 1, id: "u_" + randomHex(12), claim: claimId, scope, who, when: this.#stamp(), withdrawn_when: null, after_review_seq: null };
    this.#uses.push(use);
    this.#persist();
    return copy(use);
  }

  /** Take a claim back. It holds until the person confirms or corrects the claim again. */
  withdrawUse(claimId: string, who: string): Use {
    if (!this.#claims.has(claimId)) throw new SourcedError(`Unknown claim: "${claimId}"`);
    need(who, "use.who");
    const now = this.#stamp();
    const use: Use = { seq: this.#uses.length + 1, id: "u_" + randomHex(12), claim: claimId, scope: "private", who, when: now, withdrawn_when: now, after_review_seq: this.#lastReviewSeq() };
    this.#uses.push(use);
    this.#persist();
    return copy(use);
  }

  // -- reading what stands --

  /** Local revision for pending offers. The excerpt can survive a change of meaning in its source.
   * Include cited claims, but keep all their identifiers and source hashes off the wire. */
  claimRevision(claimId: string): string {
    const pending = [claimId];
    const visited = new Set<string>();
    const basis = [];
    const reviews = new Map(this.#reviews.map(r => [r.claim, r.id]));
    const uses = new Map(this.#uses.map(u => [u.claim, u.id]));
    while (pending.length) {
      const id = pending.pop()!;
      if (visited.has(id)) continue;
      visited.add(id);
      const claim = this.#claims.get(id);
      if (!claim) throw new SourcedError(`Unknown claim: "${id}"`);
      const sources = claim.quotes.map(q => this.#sources.get(this.#quotes.get(q)!.source)!.sha256);
      basis.push([id, reviews.get(id), uses.get(id), sources]);
      pending.push(...claim.cites);
    }
    return sha256Hex(JSON.stringify(basis));
  }


  /** The most recent review that changed what the claim says. */
  #lastRewording(claimId: string): Review | null {
    for (let i = this.#reviews.length - 1; i >= 0; i--) {
      const r = this.#reviews[i];
      if (r.claim === claimId && (r.decision === "corrected" || r.decision === "wrong_goal") && r.corrected_value) return r;
    }
    return null;
  }

  resolveClaim(claimId: string): StandingClaim {
    return copy(this.#resolve(claimId, new Map(), []));
  }

  #resolve(claimId: string, memo: Map<string, StandingClaim>, path: string[]): StandingClaim {
    const known = memo.get(claimId);
    if (known) return known;
    const claim = this.#claims.get(claimId);
    if (!claim) throw new SourcedError(`Unknown claim: "${claimId}"`);
    const revs = this.#reviews.filter((r) => r.claim === claimId);
    const latest = revs.length ? revs[revs.length - 1] : null;
    const assumed = !claim.quotes.length && !claim.cites.length;
    const state: ClaimState = latest ? latest.decision : assumed ? "assumed" : "guessed";
    let standingWording = claim.wording;
    let standingLabel = claim.label;
    // A correction stays in force until another one replaces it. A later yes is a yes to the corrected words.
    const reworded = this.#lastRewording(claimId);
    if (reworded) {
      if (claim.wording) standingWording = reworded.corrected_value!;
      else standingLabel = reworded.corrected_value!;
    }

    let lastUse: Use | null = null;
    for (const u of this.#uses) if (u.claim === claimId) lastUse = u;
    const useScope: UseScope = lastUse ? lastUse.scope : "private";
    let withdrawn = !!(lastUse && lastUse.withdrawn_when);
    if (withdrawn && lastUse) {
      let again: boolean;
      if (lastUse.after_review_seq != null) {
        const after = lastUse.after_review_seq;
        again = revs.some((r) => (r.decision === "confirmed" || r.decision === "corrected") && r.seq > after);
      } else {
        // withdrawn by an earlier version of the library: compare the two clocks as times
        const goneAt = parseTime(lastUse.withdrawn_when);
        again = revs.some((r) => {
          const t = parseTime(r.when);
          return (r.decision === "confirmed" || r.decision === "corrected") && goneAt !== null && t !== null && t > goneAt;
        });
      }
      withdrawn = !again;
    }

    let stale = false;
    for (const citedId of claim.cites) {
      if (citedId === claimId || path.includes(citedId)) {
        stale = true; // a claim that rests on itself rests on nothing
        break;
      }
      const cited = this.#resolve(citedId, memo, [...path, claimId]);
      if (["not_true", "wrong_goal", "guessed", "assumed"].includes(cited.state) || cited.withdrawn || cited.stale) {
        stale = true;
        break;
      }
      const changed = this.#lastRewording(citedId);
      if (changed) {
        let later: boolean;
        if (claim.after_review_seq != null) {
          later = changed.seq > claim.after_review_seq;
        } else {
          const a = parseTime(changed.when);
          const b = parseTime(claim.made_at);
          later = a !== null && b !== null ? a >= b : changed.when >= claim.made_at;
        }
        if (later) {
          stale = true;
          break;
        }
      }
    }

    const quotes = claim.quotes.map((id) => this.#quotes.get(id)).filter((q): q is Quote => !!q);
    if (!quotes.every((q) => this.quoteInSource(q))) stale = true; // the source no longer holds these words
    const out: StandingClaim = {
      claim, state, standing_wording: standingWording, standing_label: standingLabel, latest_review: latest,
      stale, use_scope: useScope, withdrawn, resolved_quotes: quotes,
    };
    memo.set(claimId, out);
    return out;
  }

  #resolveAll(): StandingClaim[] {
    const memo = new Map<string, StandingClaim>();
    return [...this.#claims.keys()].map((id) => this.#resolve(id, memo, []));
  }

  /** Reviewed claims that still stand. Guesses and stale claims are left out unless asked for. */
  listClaims(options: { labelPrefix?: string; quoteId?: string; includeGuessed?: boolean; includeStale?: boolean } = {}): StandingClaim[] {
    const out: StandingClaim[] = [];
    for (const sc of this.#resolveAll()) {
      if (sc.state === "not_true" || sc.state === "assumed" || sc.withdrawn) continue;
      if (sc.state === "wrong_goal" && !(sc.latest_review && sc.latest_review.corrected_value)) continue;
      if (!options.includeGuessed && sc.state === "guessed") continue;
      if (!options.includeStale && sc.stale) continue;
      if (options.labelPrefix && !sc.standing_label.startsWith(options.labelPrefix)) continue;
      if (options.quoteId && !sc.claim.quotes.includes(options.quoteId)) continue;
      out.push(sc);
    }
    return copy(out);
  }

  /** Every claim with its standing, in the order they were first saved. For review screens. */
  allClaims(): StandingClaim[] {
    return copy(this.#resolveAll());
  }

  /** Claims whose ground moved: what they cite was corrected, rejected or withdrawn, or their quote left its source. */
  staleClaims(): StandingClaim[] {
    return copy(this.#resolveAll().filter((sc) => sc.stale && !sc.withdrawn));
  }

  /** Guesses waiting for a person. */
  pendingReviews(options: { nearOnly?: boolean } = {}): StandingClaim[] {
    return copy(this.#resolveAll().filter((sc) => sc.state === "guessed" && (!options.nearOnly || sc.resolved_quotes.some((q) => q.match_kind === "near"))));
  }

  // -- encounters --

  /** Record that a person met something. It never creates or confirms a claim. */
  addEncounter(input: { who: string; app: string; thing: string; id?: string; thing_is?: EncounterThingKind; maker?: string; beside?: string; axis?: string; axis_author?: string; act?: string; when?: string }): StandingEncounter {
    const enc: Encounter = {
      seq: this.#encounters.length + 1,
      id: input.id || "e_" + randomHex(12),
      who: need(input.who, "encounter.who"),
      app: need(input.app, "encounter.app"),
      thing: need(input.thing, "encounter.thing"),
      thing_is: oneOf<EncounterThingKind>(input.thing_is ?? "source", ENCOUNTER_THING_KINDS, "encounter.thing_is"),
      maker: input.maker ?? "",
      beside: input.beside ?? "",
      axis: input.axis ?? "",
      axis_author: input.axis_author ?? "",
      act: oneOf<string>(input.act ?? "read", ENCOUNTER_ACTS, "encounter.act"),
      when: input.when || this.#stamp(),
    };
    if (this.#encounters.some((e) => e.id === enc.id)) throw new SourcedError(`Encounter "${enc.id}" is already recorded.`);
    this.#encounters.push(enc);
    this.#persist();
    const rows = this.listEncounters({ who: enc.who, thing: enc.thing, thingIs: enc.thing_is, includeFaded: true });
    return rows.find((r) => r.encounter.id === enc.id) ?? rows[rows.length - 1];
  }

  /**
   * Encounters with their pass number, the gap since the pass before, and whether a single sighting has faded.
   * Meeting a source and meeting a re-telling of it are counted on separate tracks.
   */
  listEncounters(options: { who?: string; thing?: string; thingIs?: string; app?: string; includeFaded?: boolean; fadeAfterDays?: number; now?: string } = {}): StandingEncounter[] {
    const fadeDays = options.fadeAfterDays ?? 30;
    const nowMs = parseTime(options.now) ?? this.#now().getTime();
    const rows = this.#encounters
      .filter((e) => (!options.who || e.who === options.who) && (!options.thing || e.thing === options.thing) &&
        (!options.thingIs || e.thing_is === options.thingIs) && (!options.app || e.app === options.app))
      .sort((a, b) => (a.when < b.when ? -1 : a.when > b.when ? 1 : a.seq - b.seq));
    const tracks = new Map<string, Encounter[]>();
    for (const e of rows) {
      const key = JSON.stringify([e.who, e.thing, e.thing_is]);
      if (!tracks.has(key)) tracks.set(key, []);
      tracks.get(key)!.push(e);
    }
    const byId = new Map<string, StandingEncounter>();
    for (const list of tracks.values()) {
      let prev: number | null = null;
      list.forEach((e, i) => {
        const cur = parseTime(e.when);
        let gap = cur !== null && prev !== null ? (cur - prev) / 1000 : null;
        if (gap !== null && gap < 0) gap = 0;
        prev = cur ?? prev;
        const faded = list.length === 1 && fadeDays > 0 && cur !== null && (nowMs - cur) / 1000 > fadeDays * 86400;
        byId.set(e.id, { encounter: e, pass_number: i + 1, is_first_sight: i === 0, gap_seconds: gap, faded });
      });
    }
    return copy(rows.map((e) => byId.get(e.id)!).filter((se) => options.includeFaded || !se.faded));
  }

  // -- one record, one file --

  /** The whole record as plain data, the same shape Python's `Store.export_record()` gives. */
  exportRecord(): RecordFile {
    return copy({
      format: RECORD_FORMAT,
      version: RECORD_VERSION,
      exported_at: this.#stamp(),
      sources: [...this.#sources.values()],
      quotes: [...this.#quotes.values()],
      claims: [...this.#claims.values()],
      reviews: this.#reviews,
      uses: this.#uses,
      encounters: this.#encounters,
    });
  }

  /** Load an exported record. Every row is checked on the way in, and a bad file loads nothing. */
  #load(data: any): void {
    if (!data || typeof data !== "object" || data.format !== RECORD_FORMAT) throw new SourcedError(`Not a ${RECORD_FORMAT} file.`);
    if (data.version !== RECORD_VERSION) throw new SourcedError(`Unknown ${RECORD_FORMAT} version ${data.version}; this library reads version ${RECORD_VERSION}.`);
    if (this.#sources.size || this.#quotes.size || this.#claims.size || this.#reviews.length || this.#uses.length || this.#encounters.length) {
      throw new SourcedError("Loading a record needs an empty record: this one already holds rows.");
    }
    const list = (key: string): any[] => {
      const rows = data[key] ?? [];
      if (!Array.isArray(rows)) throw new SourcedError(`${key} must be a list.`);
      return rows;
    };
    const sources = new Map<string, Source>();
    for (const s of list("sources")) {
      need(s.id, "source.id");
      if (typeof s.text !== "string" || !s.text) throw new SourcedError("source.text must not be empty.");
      const sha = sha256Hex(s.text);
      if (s.sha256 && s.sha256 !== sha) throw new SourcedError(`source.sha256 mismatch for "${s.id}".`);
      sources.set(s.id, {
        id: s.id, sha256: sha, kind: oneOf<SourceKind>(s.kind ?? "text", SOURCE_KINDS, "source.kind"), text: s.text, origin: s.origin ?? "",
        timings: copy(s.timings ?? []), messages: copy(s.messages ?? []), saved_by: s.saved_by ?? "",
      });
    }
    const quotes = new Map<string, Quote>();
    for (const q of list("quotes")) {
      need(q.id, "quote.id");
      if (!sources.has(q.source)) throw new SourcedError(`Quote "${q.id}" names unknown source "${q.source}".`);
      if (!Number.isInteger(q.start_char) || !Number.isInteger(q.end_char) || q.start_char < 0 || q.end_char <= q.start_char) {
        throw new SourcedError(`Quote "${q.id}" has no valid place in its source.`);
      }
      need(q.text, "quote.text");
      quotes.set(q.id, {
        id: q.id, source: q.source, start_char: q.start_char, end_char: q.end_char, text: q.text, before: q.before ?? "", after: q.after ?? "",
        start_sec: q.start_sec ?? null, end_sec: q.end_sec ?? null, message_id: q.message_id ?? null,
        match_kind: oneOf<MatchKind>(q.match_kind ?? "exact", MATCH_KINDS, "quote.match_kind"), diff: q.diff ?? "",
      });
    }
    const claims = new Map<string, Claim>();
    for (const c of list("claims")) {
      need(c.id, "claim.id");
      need(c.label, "claim.label");
      const claim: Claim = {
        id: c.id, label: c.label, polarity: oneOf<Polarity>(c.polarity ?? "affirms", POLARITIES, "claim.polarity"), quotes: [...(c.quotes ?? [])],
        wording: c.wording ?? "", cites: [...(c.cites ?? [])], unanticipated: !!c.unanticipated, confidence: c.confidence ?? 0,
        reason: c.reason ?? "", judge: c.judge ?? "", made_at: need(c.made_at, "claim.made_at"),
        after_review_seq: Number.isInteger(c.after_review_seq) ? c.after_review_seq : null,
      };
      for (const qid of claim.quotes) if (!quotes.has(qid)) throw new SourcedError(`Claim "${claim.id}" names unknown quote "${qid}".`);
      claims.set(claim.id, claim);
    }
    for (const c of claims.values()) for (const cid of c.cites) if (!claims.has(cid)) throw new SourcedError(`Claim "${c.id}" cites unknown claim "${cid}".`);
    const reviews: Review[] = [];
    let lastSeq = 0;
    for (const r of list("reviews")) {
      if (!claims.has(r.claim)) throw new SourcedError(`Review "${r.id}" names unknown claim "${r.claim}".`);
      if (!Number.isInteger(r.seq) || r.seq <= lastSeq) throw new SourcedError("Reviews must carry rising whole-number seq values.");
      lastSeq = r.seq;
      const decision = oneOf<Decision>(r.decision, ["confirmed", "corrected", "not_true", "wrong_goal"], "review.decision");
      checkReviewWords(decision, r.corrected_value ?? null);
      reviews.push({
        seq: r.seq, id: need(r.id, "review.id"), claim: r.claim, who: need(r.who, "review.who"), role: need(r.role, "review.role"), decision,
        corrected_value: r.corrected_value ?? null, when: need(r.when, "review.when"), device: r.device ?? "",
      });
    }
    const uses: Use[] = [];
    for (const u of list("uses")) {
      if (!claims.has(u.claim)) throw new SourcedError(`Use "${u.id}" names unknown claim "${u.claim}".`);
      const target = claims.get(u.claim)!;
      if (u.scope !== "private" && !target.quotes.length && !target.cites.length) {
        throw new SourcedError(`Use "${u.id}" would share a claim without a quote or citation.`);
      }
      uses.push({
        seq: uses.length + 1, id: need(u.id, "use.id"), claim: u.claim, scope: oneOf<UseScope>(u.scope, USE_SCOPES, "use.scope"), who: need(u.who, "use.who"),
        when: need(u.when, "use.when"), withdrawn_when: u.withdrawn_when ?? null, after_review_seq: Number.isInteger(u.after_review_seq) ? u.after_review_seq : null,
      });
    }
    const encounters: Encounter[] = [];
    for (const e of list("encounters")) {
      encounters.push({
        seq: encounters.length + 1, id: need(e.id, "encounter.id"), who: need(e.who, "encounter.who"), app: need(e.app, "encounter.app"),
        thing: need(e.thing, "encounter.thing"), thing_is: oneOf<EncounterThingKind>(e.thing_is ?? "source", ENCOUNTER_THING_KINDS, "encounter.thing_is"),
        maker: e.maker ?? "", beside: e.beside ?? "", axis: e.axis ?? "", axis_author: e.axis_author ?? "",
        act: oneOf<string>(e.act ?? "read", ENCOUNTER_ACTS, "encounter.act"), when: need(e.when, "encounter.when"),
      });
    }
    this.#sources = sources;
    this.#quotes = quotes;
    this.#claims = claims;
    this.#reviews = reviews;
    this.#uses = uses;
    this.#encounters = encounters;
  }
}
