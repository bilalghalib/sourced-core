/**
 * Two people, two records, and both say yes before any words cross.
 *
 *   1. Offer.   A has a reviewed claim and has said it may be shared. A's offer carries the claim's label and a
 *               sealed fingerprint of the claim. It carries none of the words.
 *   2. Ask.     B sees the label and asks to see the claim. That is B's yes.
 *   3. Release. A answers the ask. That is A's yes. Only now do the wording and the exact quote travel.
 *               A claim that was withdrawn, rejected, gone stale, or changed since the offer is not released.
 *   4. Receive. B checks the release against the fingerprint from step 1, and B's record notes an encounter:
 *               the app opened a representation. No inference about reading, agreement or learning follows.
 *
 * Each message is plain data and can be carried as a short code (copy, paste) with no server in between.
 * The codes are not encrypted and not signed: whoever holds a release code can read it, and a name is
 * whatever its sender typed.
 *
 * Finding who to offer to starts from a question. Everyone who answers the same question has the same topic,
 * so nothing has to read anyone's text to match them. A Question names the topic; an offer may say which
 * question it answers; a Board is a question with the offers made on it, and still carries none of the words.
 */

import { SourcedError, randomHex, sha256Hex } from "./sourced-record.ts";
import type { SourcedRecord, StandingEncounter } from "./sourced-record.ts";

export interface Offer {
  kind: "sourced-offer";
  v: 1;
  id: string;
  from: string;
  label: string;
  fingerprint: string;
  made_at: string;
  /** The id of the question this answers, when it answers one. */
  question?: string;
}

/** A question people answer. Its id is made from its words, so the same question is the same everywhere. */
export interface Question {
  kind: "sourced-question";
  v: 1;
  id: string;
  text: string;
  from: string;
  made_at: string;
}

/** A question and the offers made on it: who is open, and nothing they wrote. */
export interface Board {
  kind: "sourced-board";
  v: 1;
  question: Question;
  offers: Offer[];
  made_at: string;
}

/** What the offering side keeps to itself until it releases. */
export interface OfferKeep {
  offer_id: string;
  claim_id: string;
  salt: string;
  revision: string;
}

export interface Ask {
  kind: "sourced-ask";
  v: 1;
  offer_id: string;
  from: string;
  to: string;
  made_at: string;
}

export interface SharedCard {
  label: string;
  polarity: string;
  wording: string;
  state: string;
  from: string;
  quotes: { text: string; before: string; after: string; source: string }[];
}

export interface Release {
  kind: "sourced-release";
  v: 1;
  offer_id: string;
  from: string;
  to: string;
  salt: string;
  card: SharedCard;
  made_at: string;
}

export type ExchangeMessage = Offer | Ask | Release | Question | Board;

/** The most offers one board carries, so its code still fits in a link. */
export const BOARD_LIMIT = 30;

const CODE_PREFIX = "sourced1.";
const MAX_CODE_LENGTH = 200_000;

function exchangeStamp(): string {
  return new Date().toISOString().slice(0, 19) + "+00:00";
}

/** An offer id as this library makes them. A pasted code cannot bring any other key into a page's own lists. */
function checkedOfferId(value: unknown): string {
  if (typeof value !== "string" || !/^o_[0-9a-f]{12}$/.test(value)) throw new SourcedError("This code names no offer.");
  return value;
}

function checkedText(value: unknown, what: string, max = 2000): string {
  if (typeof value !== "string" || !value.trim() || value.length > max) throw new SourcedError(`${what} is missing or too long.`);
  return value;
}

/** The card with its keys in a fixed order, so the same claim always gives the same fingerprint. */
function cardText(card: SharedCard): string {
  return JSON.stringify([card.label, card.polarity, card.wording, card.state, card.from, card.quotes.map((q) => [q.text, q.before, q.after, q.source])]);
}

function cardFingerprint(salt: string, card: SharedCard): string {
  return sha256Hex(salt + "\n" + cardText(card));
}

/** The claim as it stands now, if it may be shared. Throws with the reason when it may not. */
function shareableCard(record: SourcedRecord, claimId: string, from: string): SharedCard {
  const sc = record.resolveClaim(claimId);
  if (sc.withdrawn) throw new SourcedError("This claim was taken back, so it is not shared.");
  if (sc.state !== "confirmed" && sc.state !== "corrected") throw new SourcedError("Only a claim you have said yes to can be shared.");
  if (sc.stale) throw new SourcedError("What this claim rests on has changed. Review it again before sharing it.");
  if (sc.use_scope === "private") throw new SourcedError("This claim is private. Say it may be shared first.");
  // Corrections to label-only claims replace the label itself. An offer would disclose the correction.
  if (!sc.claim.wording.trim()) throw new SourcedError("Give the claim separate wording and a public topic before offering it.");
  checkedText(sc.standing_label, "The public topic", QUESTION_MAX);
  return {
    label: sc.standing_label,
    polarity: sc.claim.polarity,
    wording: sc.standing_wording,
    state: sc.state,
    from,
    // The surrounding text and source ID belong to the local record. Keep empty v1 fields for older readers.
    quotes: sc.resolved_quotes.map((q) => ({ text: q.text, before: "", after: "", source: "" })),
  };
}

/** Step 1. A offers a claim: the label goes out, the words stay home. */
export function makeOffer(record: SourcedRecord, claimId: string, from: string, question?: Question): { offer: Offer; keep: OfferKeep } {
  checkedText(from, "Your name", 80);
  const card = shareableCard(record, claimId, from);
  if (question && card.label !== question.text) throw new SourcedError("This claim is not an answer to that question.");
  const salt = randomHex(32);
  const id = "o_" + randomHex(12);
  const offer: Offer = { kind: "sourced-offer", v: 1, id, from, label: card.label, fingerprint: cardFingerprint(salt, card), made_at: exchangeStamp() };
  if (question) offer.question = question.id;
  return { offer, keep: { offer_id: id, claim_id: claimId, salt, revision: record.claimRevision(claimId) } };
}

/** The longest question, in characters. A question is also the label of every answer to it. */
export const QUESTION_MAX = 200;

/** The id of a question, made from its words with spaces and capitals evened out. */
export function questionId(text: string): string {
  return "q_" + sha256Hex(text.trim().replace(/\s+/g, " ").toLowerCase()).slice(0, 12);
}

/** A question to put to people. Whoever answers it can offer their answer on it. */
export function makeQuestion(text: string, from: string): Question {
  checkedText(from, "Your name", 80);
  const clean = checkedText(text, "The question", 2000).trim().replace(/\s+/g, " ");
  if (clean.length > QUESTION_MAX) throw new SourcedError(`A question can be at most ${QUESTION_MAX} characters.`);
  return { kind: "sourced-question", v: 1, id: questionId(clean), text: clean, from, made_at: exchangeStamp() };
}

/**
 * The board for a question: the offers made on it, newest first, one per person, at most BOARD_LIMIT.
 * Offers on other questions are left out. Like each offer, the board carries no one's words.
 */
export function makeBoard(question: Question, offers: Offer[]): Board {
  const byPerson = new Map<string, Offer>();
  for (const o of [...offers].sort((a, b) => (a.made_at < b.made_at ? 1 : a.made_at > b.made_at ? -1 : 0))) {
    if (o.question !== question.id || o.label !== question.text) continue;
    if (!byPerson.has(o.from)) byPerson.set(o.from, o);
  }
  return { kind: "sourced-board", v: 1, question, offers: [...byPerson.values()].slice(0, BOARD_LIMIT), made_at: exchangeStamp() };
}

/** Step 2. B asks to see what was offered. */
export function makeAsk(offer: Offer, from: string): Ask {
  checkedText(from, "Your name", 80);
  if (from === offer.from) throw new SourcedError("This is your own offer.");
  return { kind: "sourced-ask", v: 1, offer_id: offer.id, from, to: offer.from, made_at: exchangeStamp() };
}

/** The exact card the sender can inspect locally before agreeing to share. */
export function previewOffer(record: SourcedRecord, offer: Offer, keep: OfferKeep): SharedCard {
  if (keep.offer_id !== offer.id) throw new SourcedError("This is a different offer.");
  const card = shareableCard(record, keep.claim_id, offer.from);
  if (keep.revision !== record.claimRevision(keep.claim_id)) {
    throw new SourcedError("The source, review or sharing permission may have changed. Check the context and make a new offer.");
  }
  if (card.label !== offer.label || cardFingerprint(keep.salt, card) !== offer.fingerprint) {
    throw new SourcedError("The content to share has changed. Offer it again.");
  }
  return card;
}

/** Step 3. Recheck the record at the moment of release, even after a successful preview. */
export function makeRelease(record: SourcedRecord, offer: Offer, keep: OfferKeep, ask: Ask): Release {
  if (ask.offer_id !== offer.id) throw new SourcedError("This ask is for a different offer.");
  if (ask.to !== offer.from) throw new SourcedError("This ask was sent to someone else.");
  if (ask.from === offer.from) throw new SourcedError("This is your own offer.");
  const card = previewOffer(record, offer, keep);
  return { kind: "sourced-release", v: 1, offer_id: offer.id, from: offer.from, to: ask.from, salt: keep.salt, card, made_at: exchangeStamp() };
}

/** True when a release is exactly what the offer promised. */
export function releaseMatchesOffer(offer: Offer, release: Release): boolean {
  return release.offer_id === offer.id && release.from === offer.from && release.card.from === offer.from &&
    release.card.label === offer.label && cardFingerprint(release.salt, release.card) === offer.fingerprint;
}

/** Step 4. The app can open a release in the background. Only record what it observed. */
export function receiveRelease(record: SourcedRecord, offer: Offer, release: Release, me: string): StandingEncounter {
  if (release.to !== me) throw new SourcedError("This was shared with someone else.");
  if (!releaseMatchesOffer(offer, release)) throw new SourcedError("This is not what was offered, so it was not taken in.");
  const thing = "claim:" + offer.id;
  const seen = record.listEncounters({ who: me, thing, thingIs: "representation", includeFaded: true });
  if (seen.length) return seen[0];
  return record.addEncounter({ who: me, app: "exchange", thing, thing_is: "representation", maker: offer.from, axis: offer.label, act: "opened" });
}

function toBase64Url(textIn: string): string {
  const bytes = new TextEncoder().encode(textIn);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(code: string): string {
  const padded = code.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (code.length % 4)) % 4);
  const binary = atob(padded);
  return new TextDecoder("utf-8", { fatal: true }).decode(Uint8Array.from(binary, (c) => c.charCodeAt(0)));
}

/** A message as a code a person can copy and paste. */
export function encodeMessage(message: ExchangeMessage): string {
  if (message.kind === "sourced-board") {
    const offers = message.offers.map(({ id, from, fingerprint, made_at }) => ({ id, from, fingerprint, made_at }));
    return CODE_PREFIX + toBase64Url(JSON.stringify({ ...message, offers }));
  }
  return CODE_PREFIX + toBase64Url(JSON.stringify(message));
}

function checkedOffer(m: any, made_at: string): Offer {
  if (!m || typeof m !== "object") throw new SourcedError("This code is damaged. Copy it again, all of it.");
  if (typeof m.fingerprint !== "string" || !/^[0-9a-f]{64}$/.test(m.fingerprint)) throw new SourcedError("This offer has no fingerprint.");
  const offer: Offer = { kind: "sourced-offer", v: 1, id: checkedOfferId(m.id), from: checkedText(m.from, "sender", 80), label: checkedText(m.label, "label", 200), fingerprint: m.fingerprint, made_at };
  if (m.question !== undefined) {
    if (typeof m.question !== "string" || !/^q_[0-9a-f]{12}$/.test(m.question)) throw new SourcedError("This offer names no question.");
    offer.question = m.question;
  }
  return offer;
}

/** A question from outside. Its id is worked out again from its words, so a code cannot pass one question off as another. */
function checkedQuestion(m: any, made_at: string): Question {
  if (!m || typeof m !== "object") throw new SourcedError("This code is damaged. Copy it again, all of it.");
  const text = checkedText(m.text, "The question", QUESTION_MAX);
  if (text !== text.trim().replace(/\s+/g, " ")) throw new SourcedError("This question is damaged. Copy it again, all of it.");
  return { kind: "sourced-question", v: 1, id: questionId(text), text, from: checkedText(m.from, "sender", 80), made_at };
}

/** Read a pasted code. Everything in it is checked, because it comes from outside. */
export function decodeMessage(code: string): ExchangeMessage {
  const trimmed = String(code).trim();
  if (!trimmed.startsWith(CODE_PREFIX) || trimmed.length > MAX_CODE_LENGTH) throw new SourcedError("This is not a Sourced code.");
  let m: any;
  try {
    m = JSON.parse(fromBase64Url(trimmed.slice(CODE_PREFIX.length)));
  } catch {
    throw new SourcedError("This code is damaged. Copy it again, all of it.");
  }
  if (!m || typeof m !== "object" || m.v !== 1) throw new SourcedError("This code is from a version this page does not read.");
  const made_at = typeof m.made_at === "string" ? m.made_at.slice(0, 40) : "";
  if (m.kind === "sourced-offer") {
    return checkedOffer(m, made_at);
  }
  if (m.kind === "sourced-question") return checkedQuestion(m, made_at);
  if (m.kind === "sourced-board") {
    if (!Array.isArray(m.offers) || m.offers.length > BOARD_LIMIT) throw new SourcedError("This board is damaged. Copy it again, all of it.");
    const question = checkedQuestion(m.question, typeof m.question?.made_at === "string" ? m.question.made_at.slice(0, 40) : "");
    // On a board every offer answers the board's question, so the code leaves each offer's label out.
    const offers = m.offers.map((o: any) => checkedOffer({ ...o, label: question.text, question: question.id }, typeof o?.made_at === "string" ? o.made_at.slice(0, 40) : ""));
    return { kind: "sourced-board", v: 1, question, offers, made_at };
  }
  if (m.kind === "sourced-ask") {
    return { kind: "sourced-ask", v: 1, offer_id: checkedOfferId(m.offer_id), from: checkedText(m.from, "sender", 80), to: checkedText(m.to, "receiver", 80), made_at };
  }
  if (m.kind === "sourced-release") {
    const c = m.card;
    if (!c || typeof c !== "object" || !Array.isArray(c.quotes) || c.quotes.length > 50) throw new SourcedError("This code is damaged. Copy it again, all of it.");
    const card: SharedCard = {
      label: checkedText(c.label, "label", 200), polarity: checkedText(c.polarity, "polarity", 20), wording: typeof c.wording === "string" ? c.wording.slice(0, 5000) : "",
      state: checkedText(c.state, "state", 20), from: checkedText(c.from, "sender", 80),
      quotes: c.quotes.map((q: any) => ({ text: checkedText(q.text, "quote", 20000), before: String(q.before ?? "").slice(0, 200), after: String(q.after ?? "").slice(0, 200), source: String(q.source ?? "").slice(0, 200) })),
    };
    return { kind: "sourced-release", v: 1, offer_id: checkedOfferId(m.offer_id), from: checkedText(m.from, "sender", 80), to: checkedText(m.to, "receiver", 80), salt: checkedText(m.salt, "salt", 80), card, made_at };
  }
  throw new SourcedError("This is not a Sourced code.");
}
