import assert from "node:assert/strict";
import { test } from "node:test";
import { decodeMessage, encodeMessage, makeAsk, makeOffer, makeRelease, previewOffer, receiveRelease, releaseMatchesOffer } from "../src/sourced-exchange.ts";
import type { Offer, Release } from "../src/sourced-exchange.ts";
import { SourcedError, SourcedRecord } from "../src/sourced-record.ts";

function amal(): SourcedRecord {
  const r = new SourcedRecord();
  r.addSource({ id: "note", text: "I know how to graft apple trees. قَالَ الْمُعَلِّمُ إِنَّ الصَّبْرَ مِفْتَاحُ الْفَرَجِ." });
  const q = r.cutQuote("note", "I know how to graft apple trees.").quotes[0];
  r.addClaim({ id: "graft", label: "skill.grafting", quotes: [q.id], wording: "Can teach apple grafting" });
  return r;
}

test("nothing is offered until the person has said yes and said it may be shared", () => {
  const a = amal();
  assert.throws(() => makeOffer(a, "graft", "Amal"), /said yes/);
  a.review("graft", "Amal", "person", "confirmed");
  assert.throws(() => makeOffer(a, "graft", "Amal"), /private/);
  a.setUse("graft", "project", "Amal");
  const { offer } = makeOffer(a, "graft", "Amal");
  assert.equal(offer.label, "skill.grafting");
});

test("an offer carries the label and none of the words", () => {
  const a = amal();
  a.review("graft", "Amal", "person", "confirmed");
  a.setUse("graft", "project", "Amal");
  const { offer, keep } = makeOffer(a, "graft", "Amal");
  const sent = JSON.stringify(offer) + encodeMessage(offer);
  for (const hidden of ["apple", "graft apple", "Can teach", keep.salt, "note"]) assert.ok(!sent.includes(hidden), hidden);
  assert.deepEqual(Object.keys(offer).sort(), ["fingerprint", "from", "id", "kind", "label", "made_at", "v"]);
  // two offers of the same claim do not share a fingerprint, so they cannot be linked by it
  assert.notEqual(makeOffer(a, "graft", "Amal").offer.fingerprint, offer.fingerprint);
});

test("both say yes: offer, ask, release, and the receiver has met it but does not know it", () => {
  const a = amal();
  a.review("graft", "Amal", "person", "confirmed");
  a.setUse("graft", "project", "Amal");
  const b = new SourcedRecord();
  const { offer, keep } = makeOffer(a, "graft", "Amal");

  const offerAtB = decodeMessage(encodeMessage(offer)) as Offer;
  const ask = makeAsk(offerAtB, "Bilal");
  const release = makeRelease(a, offer, keep, decodeMessage(encodeMessage(ask)) as any);
  const releaseAtB = decodeMessage(encodeMessage(release)) as Release;

  assert.ok(releaseMatchesOffer(offerAtB, releaseAtB));
  assert.equal(releaseAtB.card.wording, "Can teach apple grafting");
  assert.equal(releaseAtB.card.quotes[0].text, "I know how to graft apple trees.");
  const met = receiveRelease(b, offerAtB, releaseAtB, "Bilal");
  assert.equal(met.encounter.thing_is, "representation");
  assert.equal(met.encounter.act, "opened");
  assert.equal(met.encounter.maker, "Amal");
  assert.equal(b.listClaims({ includeGuessed: true }).length, 0); // met is not known
  assert.equal(b.allClaims().length, 0);
  receiveRelease(b, offerAtB, releaseAtB, "Bilal");
  assert.equal(b.listEncounters({ includeFaded: true }).length, 1); // taking it in twice is one meeting
});

test("only the selected words travel, while the original quote anchors stay local", () => {
  const r = new SourcedRecord();
  const source = "private-file-24";
  r.addSource({ id: source, text: "Private preface. We can bring 12 boxes. Private closing." });
  const q = r.cutQuote(source, "We can bring 12 boxes.").quotes[0];
  assert.ok(q.before.includes("preface") && q.after.includes("closing"));
  r.addClaim({ id: "count", label: "pickup", wording: "12 boxes", quotes: [q.id] });
  r.review("count", "Amal", "person", "confirmed");
  r.setUse("count", "project", "Amal");
  const { offer, keep } = makeOffer(r, "count", "Amal");
  const before = r.exportRecord();
  const preview = previewOffer(r, offer, keep);
  const ask = makeAsk(offer, "Bilal");
  const code = encodeMessage(makeRelease(r, offer, keep, ask));
  const wire = Buffer.from(code.slice("sourced1.".length), "base64url").toString("utf8");
  for (const hidden of [source, "Private preface", "Private closing"]) assert.ok(!wire.includes(hidden));
  const release = decodeMessage(code) as Release;
  assert.deepEqual(release.card, preview);
  assert.deepEqual(preview.quotes, [{ text: q.text, before: "", after: "", source: "" }]);
  assert.ok(releaseMatchesOffer(offer, release));
  assert.deepEqual(r.exportRecord(), before);
  assert.throws(() => makeRelease(r, offer, keep, { ...ask, from: "Amal" }), /your own/);
});

test("a claim taken back, rejected or changed after the offer is not released", () => {
  for (const change of [
    (a: SourcedRecord) => a.withdrawUse("graft", "Amal"),
    (a: SourcedRecord) => a.review("graft", "Amal", "person", "not_true"),
    (a: SourcedRecord) => a.review("graft", "Amal", "person", "corrected", "Can teach pear grafting"),
    (a: SourcedRecord) => a.setUse("graft", "private", "Amal"),
    (a: SourcedRecord) => a.addSource({ id: "note", text: "I never grafted anything." }),
  ]) {
    const a = amal();
    a.review("graft", "Amal", "person", "confirmed");
    a.setUse("graft", "project", "Amal");
    const { offer, keep } = makeOffer(a, "graft", "Amal");
    const ask = makeAsk(offer, "Bilal");
    assert.equal(previewOffer(a, offer, keep).wording, "Can teach apple grafting");
    change(a);
    assert.throws(() => previewOffer(a, offer, keep), SourcedError);
    assert.throws(() => makeRelease(a, offer, keep, ask), SourcedError);
  }
});

test("a correction to a label-only claim never becomes a public topic", () => {
  const a = amal();
  a.addClaim({ id: "label", label: "private answer", quotes: a.getClaim("graft")!.quotes });
  a.review("label", "Amal", "person", "corrected", "Private correction");
  a.setUse("label", "project", "Amal");
  assert.throws(() => makeOffer(a, "label", "Amal"), /separate wording/);
});

test("a pending offer cannot outlive its source context, review or permission", () => {
  for (const change of [
    (a: SourcedRecord) => a.addSource({ id: "note", text: "I know how to graft apple trees. Please do not sign me up to teach." }),
    (a: SourcedRecord) => { a.review("graft", "Amal", "person", "not_true"); a.review("graft", "Amal", "person", "confirmed"); },
    (a: SourcedRecord) => { a.setUse("graft", "private", "Amal"); a.setUse("graft", "project", "Amal"); },
  ]) {
    const a = amal();
    a.review("graft", "Amal", "person", "confirmed");
    a.setUse("graft", "project", "Amal");
    const { offer, keep } = makeOffer(a, "graft", "Amal");
    assert.ok(!JSON.stringify(offer).includes(keep.revision));
    const ask = makeAsk(offer, "Bilal");
    a.addSource({ id: "unrelated", text: "An unrelated entry" });
    assert.equal(previewOffer(a, offer, keep).label, "skill.grafting");
    change(a);
    assert.equal(a.resolveClaim("graft").stale, false);
    assert.throws(() => makeRelease(a, offer, keep, ask), /new offer/);
    const fresh = makeOffer(a, "graft", "Amal");
    assert.ok(previewOffer(a, fresh.offer, fresh.keep));
  }
});

test("an indirect citation also depends on the original source context", () => {
  const a = amal();
  a.review("graft", "Amal", "person", "confirmed");
  a.addClaim({ id: "plan", label: "course", wording: "Invite Amal", cites: ["graft"] });
  a.review("plan", "Amal", "person", "confirmed");
  a.setUse("plan", "project", "Amal");
  const { offer, keep } = makeOffer(a, "plan", "Amal");
  a.addSource({ id: "note", text: "I know how to graft apple trees. I am away this year." });
  assert.throws(() => previewOffer(a, offer, keep), /new offer/);
});

test("a release that is not what was offered is not taken in", () => {
  const a = amal();
  a.review("graft", "Amal", "person", "confirmed");
  a.setUse("graft", "project", "Amal");
  const { offer, keep } = makeOffer(a, "graft", "Amal");
  const release = makeRelease(a, offer, keep, makeAsk(offer, "Bilal"));
  const b = new SourcedRecord();
  const swapped: Release = JSON.parse(JSON.stringify(release));
  swapped.card.wording = "Owes Bilal money";
  assert.ok(!releaseMatchesOffer(offer, swapped));
  assert.throws(() => receiveRelease(b, offer, swapped, "Bilal"), /not what was offered/);
  const requoted: Release = JSON.parse(JSON.stringify(release));
  requoted.card.quotes[0].text = "I know how to graft";
  assert.throws(() => receiveRelease(b, offer, requoted, "Bilal"), SourcedError);
  assert.throws(() => receiveRelease(b, offer, release, "Carla"), /someone else/);
  assert.equal(b.listEncounters({ includeFaded: true }).length, 0);
  assert.throws(() => makeAsk(offer, "Amal"), /your own/);
  const other = makeOffer(a, "graft", "Amal");
  assert.throws(() => makeRelease(a, other.offer, keep, makeAsk(other.offer, "Bilal")), SourcedError);
});

test("pasted codes are checked", () => {
  for (const bad of ["", "hello", "sourced1.", "sourced1.!!!", "sourced1." + btoa("{}"), "sourced1." + btoa('{"v":1,"kind":"sourced-offer","id":"o","from":"A","label":"x","fingerprint":"zz"}'),
    "sourced1." + btoa('{"v":2,"kind":"sourced-offer"}'), "sourced1." + btoa('{"v":1,"kind":"sourced-release","offer_id":"o","from":"A","to":"B","salt":"s","card":{"quotes":"x"}}')]) {
    assert.throws(() => decodeMessage(bad), SourcedError, bad);
  }
  for (const id of ["__proto__", "constructor", "o_123", "o_" + "g".repeat(12), 7]) {
    assert.throws(() => decodeMessage("sourced1." + btoa(JSON.stringify({ v: 1, kind: "sourced-ask", offer_id: id, from: "B", to: "A" }))), /names no offer/);
    assert.throws(() => decodeMessage("sourced1." + btoa(JSON.stringify({ v: 1, kind: "sourced-offer", id, from: "A", label: "x", fingerprint: "0".repeat(64) }))), /names no offer/);
  }
  const a = amal();
  a.review("graft", "Amal", "person", "confirmed");
  a.setUse("graft", "project", "Amal");
  const { offer } = makeOffer(a, "graft", "Amal");
  const withExtra = { ...offer, wording: "smuggled", card: { wording: "smuggled" } };
  const decoded = decodeMessage("sourced1." + btoa(JSON.stringify(withExtra))) as any;
  assert.equal(decoded.wording, undefined);
  assert.equal(decoded.card, undefined);
  assert.deepEqual(decodeMessage("  " + encodeMessage(offer) + "\n"), offer);
});

import { BOARD_LIMIT, makeBoard, makeQuestion, questionId } from "../src/sourced-exchange.ts";
import type { Board } from "../src/sourced-exchange.ts";

/** A person who has answered the question, said yes to their answer, and said it may be shared. */
function answered(name: string, questionText: string, answer: string): SourcedRecord {
  const r = new SourcedRecord({ device: "test" });
  r.addSource({ id: "answer", text: answer, origin: "My answer" });
  const cut = r.cutQuote("answer", answer);
  r.addClaim({ id: "a", label: questionText, wording: "My answer", quotes: cut.quotes.map((q) => q.id), judge: "person" });
  r.review("a", name, "person", "confirmed");
  r.setUse("a", "project", name);
  return r;
}

test("a question is the same question wherever it is typed", () => {
  const q = makeQuestion("  What did you learn   this week? ", "Amal");
  assert.equal(q.text, "What did you learn this week?");
  assert.equal(q.id, questionId("what did you learn this week?"));
  assert.match(q.id, /^q_[0-9a-f]{12}$/);
  assert.notEqual(q.id, questionId("What did you learn this year?"));
  assert.deepEqual(decodeMessage(encodeMessage(q)), q);
  assert.throws(() => makeQuestion("", "Amal"), SourcedError);
  assert.throws(() => makeQuestion("x".repeat(201), "Amal"), /at most 200/);
  // A code cannot pass one question off under another's id.
  const forged = { ...q, id: questionId("something else") };
  assert.equal((decodeMessage("sourced1." + btoa(JSON.stringify(forged))) as any).id, q.id);
});

test("a board says who is open on a question and carries none of their words", () => {
  const q = makeQuestion("What did you learn this week?", "Amal");
  const amalRecord = answered("Amal", q.text, "Grafting works best in early spring, my aunt showed me.");
  const bilalRecord = answered("Bilal", q.text, "I learned to say no to a second project.");
  const a = makeOffer(amalRecord, "a", "Amal", q);
  const b = makeOffer(bilalRecord, "a", "Bilal", q);
  assert.equal(a.offer.question, q.id);
  assert.deepEqual(decodeMessage(encodeMessage(a.offer)), a.offer);

  const other = makeQuestion("Something else?", "Amal");
  const offTopic = makeOffer(answered("Carla", other.text, "Elsewhere."), "a", "Carla", other);
  const board = makeBoard(q, [a.offer, b.offer, offTopic.offer, a.offer]);
  assert.deepEqual(board.offers.map((o) => o.from).sort(), ["Amal", "Bilal"]);

  const code = encodeMessage(board);
  const carried = Buffer.from(code.slice("sourced1.".length), "base64url").toString("utf8");
  for (const hidden of ["Grafting", "aunt", "second project", "My answer"]) assert.ok(!carried.includes(hidden), hidden);
  const back = decodeMessage(code) as Board;
  assert.deepEqual(back.question, q);
  assert.deepEqual(back.offers.map((o) => [o.id, o.from, o.label, o.question, o.fingerprint]).sort(), board.offers.map((o) => [o.id, o.from, o.label, o.question, o.fingerprint]).sort());

  // The handshake from the board is the same one: ask, yes, and the words arrive and check out.
  const fromBoard = back.offers.find((o) => o.from === "Amal")!;
  const release = makeRelease(amalRecord, a.offer, a.keep, makeAsk(fromBoard, "Bilal"));
  assert.ok(releaseMatchesOffer(fromBoard, release));
  assert.equal(release.card.quotes[0].text, "Grafting works best in early spring, my aunt showed me.");
  assert.equal(receiveRelease(bilalRecord, fromBoard, release, "Bilal").encounter.maker, "Amal");

  // An offer can only go on the question its claim answers.
  assert.throws(() => makeOffer(amalRecord, "a", "Amal", other), /not an answer/);
});

test("a board keeps one offer per person and stays small enough for a link", () => {
  const q = makeQuestion("What did you learn this week?", "Amal");
  const offers: Offer[] = [];
  for (let i = 0; i < BOARD_LIMIT + 5; i++) offers.push(makeOffer(answered(`Person ${i}`, q.text, `Answer ${i}`), "a", `Person ${i}`, q).offer);
  const board = makeBoard(q, offers);
  assert.equal(board.offers.length, BOARD_LIMIT);
  assert.ok(encodeMessage(board).length < 8000, String(encodeMessage(board).length));
  const tooMany = { ...board, offers: [...board.offers, ...board.offers] };
  assert.throws(() => decodeMessage("sourced1." + Buffer.from(JSON.stringify(tooMany)).toString("base64url")), /damaged/);
  const badOffer = { ...board, offers: [{ id: "__proto__", from: "X", fingerprint: "0".repeat(64) }] };
  assert.throws(() => decodeMessage("sourced1." + Buffer.from(JSON.stringify(badOffer)).toString("base64url")), /names no offer/);
});
