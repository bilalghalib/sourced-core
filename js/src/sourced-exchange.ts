/**
 * Two people, two records, and both say yes before any words cross.
 *
 *   1. Offer.   A has a reviewed claim and has said it may be shared. A's offer carries the claim's label and a
 *               sealed fingerprint of the claim. It carries none of the words.
 *   2. Ask.     B sees the label and asks to see the claim. That is B's yes.
 *   3. Release. A answers the ask. That is A's yes. Only now do the wording and the exact quote travel.
 *               A claim that was withdrawn, rejected, gone stale, or changed since the offer is not released.
 *   4. Receive. B checks the release against the fingerprint from step 1, and B's record notes an encounter:
 *               B has met A's claim. It does not become something B's record says B knows.
 *
 * Each message is plain data and can be carried as a short code (copy, paste) with no server in between.
 * The codes are not encrypted and not signed: whoever holds a release code can read it, and a name is
 * whatever its sender typed. This is the handshake only. Finding who to offer to is a different piece.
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
}

/** What the offering side keeps to itself until it releases. */
export interface OfferKeep {
  offer_id: string;
  claim_id: string;
  salt: string;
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

export type ExchangeMessage = Offer | Ask | Release;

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
  return {
    label: sc.standing_label,
    polarity: sc.claim.polarity,
    wording: sc.standing_wording,
    state: sc.state,
    from,
    quotes: sc.resolved_quotes.map((q) => ({ text: q.text, before: q.before, after: q.after, source: q.source })),
  };
}

/** Step 1. A offers a claim: the label goes out, the words stay home. */
export function makeOffer(record: SourcedRecord, claimId: string, from: string): { offer: Offer; keep: OfferKeep } {
  checkedText(from, "Your name", 80);
  const card = shareableCard(record, claimId, from);
  const salt = randomHex(32);
  const id = "o_" + randomHex(12);
  return {
    offer: { kind: "sourced-offer", v: 1, id, from, label: card.label, fingerprint: cardFingerprint(salt, card), made_at: exchangeStamp() },
    keep: { offer_id: id, claim_id: claimId, salt },
  };
}

/** Step 2. B asks to see what was offered. */
export function makeAsk(offer: Offer, from: string): Ask {
  checkedText(from, "Your name", 80);
  if (from === offer.from) throw new SourcedError("This is your own offer.");
  return { kind: "sourced-ask", v: 1, offer_id: offer.id, from, to: offer.from, made_at: exchangeStamp() };
}

/** Step 3. A says yes to the ask. The claim is read again now, so a withdrawal or a change since the offer stops it. */
export function makeRelease(record: SourcedRecord, offer: Offer, keep: OfferKeep, ask: Ask): Release {
  if (ask.offer_id !== offer.id || keep.offer_id !== offer.id) throw new SourcedError("This ask is for a different offer.");
  if (ask.to !== offer.from) throw new SourcedError("This ask was sent to someone else.");
  const card = shareableCard(record, keep.claim_id, offer.from);
  if (cardFingerprint(keep.salt, card) !== offer.fingerprint) throw new SourcedError("This claim changed since you offered it. Offer it again.");
  return { kind: "sourced-release", v: 1, offer_id: offer.id, from: offer.from, to: ask.from, salt: keep.salt, card, made_at: exchangeStamp() };
}

/** True when a release is exactly what the offer promised. */
export function releaseMatchesOffer(offer: Offer, release: Release): boolean {
  return release.offer_id === offer.id && release.from === offer.from && release.card.from === offer.from &&
    release.card.label === offer.label && cardFingerprint(release.salt, release.card) === offer.fingerprint;
}

/** Step 4. B notes in B's own record that B met A's claim. Refused if the release is not what was offered. */
export function receiveRelease(record: SourcedRecord, offer: Offer, release: Release, me: string): StandingEncounter {
  if (release.to !== me) throw new SourcedError("This was shared with someone else.");
  if (!releaseMatchesOffer(offer, release)) throw new SourcedError("This is not what was offered, so it was not taken in.");
  const thing = "claim:" + offer.id;
  const seen = record.listEncounters({ who: me, thing, thingIs: "representation", includeFaded: true });
  if (seen.length) return seen[0];
  return record.addEncounter({ who: me, app: "exchange", thing, thing_is: "representation", maker: offer.from, axis: offer.label, act: "read" });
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
  return CODE_PREFIX + toBase64Url(JSON.stringify(message));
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
    if (typeof m.fingerprint !== "string" || !/^[0-9a-f]{64}$/.test(m.fingerprint)) throw new SourcedError("This offer has no fingerprint.");
    return { kind: "sourced-offer", v: 1, id: checkedOfferId(m.id), from: checkedText(m.from, "sender", 80), label: checkedText(m.label, "label", 200), fingerprint: m.fingerprint, made_at };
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
