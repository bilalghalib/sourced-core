import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { checkQuote } from "../../ts/sourced-quote-check.ts";
import { SourcedError, SourcedRecord, memoryStorage, sha256Hex } from "../src/sourced-record.ts";

test("sha256 matches the published test vectors", () => {
  assert.equal(sha256Hex(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  assert.equal(sha256Hex("abc"), "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad");
  assert.equal(sha256Hex("abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq"), "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1");
  assert.equal(sha256Hex("a".repeat(1000)), "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3");
});

test("the shared quote check cases hold", () => {
  const data = JSON.parse(readFileSync(new URL("../../tests/quote_check_cases.json", import.meta.url), "utf8"));
  for (const c of data.cases) {
    const res = checkQuote(data.source_text, c.proposed);
    assert.equal(res.outcome, c.expected_outcome, c.name);
    assert.deepEqual(res.quotes.map((q) => q.text), c.expected_quotes, c.name);
  }
});

test("a record comes back from its storage with its rules", () => {
  const storage = memoryStorage();
  const first = new SourcedRecord({ storage });
  first.addSource({ id: "s", text: "I can meet Friday this week." });
  const q = first.cutQuote("s", "I can meet Friday this week.").quotes[0];
  first.addClaim({ id: "c", label: "availability", quotes: [q.id], wording: "Fridays work for me" });
  first.review("c", "bilal", "person", "corrected", "This Friday only");

  const second = new SourcedRecord({ storage });
  assert.equal(second.resolveClaim("c").standing_wording, "This Friday only");
  assert.throws(() => second.addClaim({ id: "c", label: "availability", quotes: [q.id], wording: "Any day" }), SourcedError);
  second.review("c", "bilal", "person", "confirmed");
  assert.equal(new SourcedRecord({ storage }).resolveClaim("c").state, "confirmed");
  assert.equal(new SourcedRecord({ storage }).listReviews("c").length, 2);
});

test("what a caller is handed cannot change the record", () => {
  const record = new SourcedRecord();
  record.addSource({ id: "s", text: "The answer was yes." });
  const q = record.cutQuote("s", "The answer was yes.").quotes[0];
  record.addClaim({ id: "c", label: "answer", quotes: [q.id], wording: "Yes" });
  const rev = record.review("c", "bilal", "person", "confirmed");
  rev.decision = "not_true";
  record.listReviews("c")[0].decision = "not_true";
  record.resolveClaim("c").claim.wording = "No";
  record.getSource("s")!.text = "The answer was no.";
  record.exportRecord().reviews.length = 0;
  const sc = record.resolveClaim("c");
  assert.equal(sc.state, "confirmed");
  assert.equal(sc.standing_wording, "Yes");
  assert.equal(record.getSource("s")!.text, "The answer was yes.");
  assert.equal(record.listReviews("c").length, 1);
});

test("unreadable or foreign saved text is refused and left alone", () => {
  assert.throws(() => new SourcedRecord({ storage: memoryStorage("{not json") }), SourcedError);
  assert.throws(() => new SourcedRecord({ storage: memoryStorage('{"format":"something-else","version":1}') }), SourcedError);
  const storage = memoryStorage("{not json");
  assert.throws(() => new SourcedRecord({ storage }), SourcedError);
  assert.equal(storage.load(), "{not json");
});

test("a failed write changes nothing", () => {
  const storage = memoryStorage();
  const record = new SourcedRecord({ storage });
  record.addSource({ id: "s", text: "Some words to rest on." });
  const before = storage.load();
  assert.throws(() => record.addClaim({ id: "a", label: "x", quotes: ["q_missing"] }), SourcedError);
  assert.throws(() => record.review("nobody", "bilal", "person", "confirmed"), SourcedError);
  assert.throws(() => record.withdrawUse("nobody", "bilal"), SourcedError);
  assert.throws(() => record.addSource({ id: "s2", text: "" }), SourcedError);
  assert.equal(JSON.stringify({ ...JSON.parse(storage.load()!), exported_at: "" }), JSON.stringify({ ...JSON.parse(before!), exported_at: "" }));
});

test("context around a quote never splits an emoji", () => {
  const record = new SourcedRecord();
  const text = "😀".repeat(40) + " the plan " + "🎉".repeat(40);
  record.addSource({ id: "s", text });
  const q = record.cutQuote("s", "the plan").quotes[0];
  assert.equal(q.start_char, 41);
  assert.equal(q.before, "😀".repeat(31) + " ");
  assert.equal(q.after, " " + "🎉".repeat(31));
  assert.ok(record.quoteInSource(q));
});

test("a clock can be passed in, and times are written as Python writes them", () => {
  const record = new SourcedRecord({ now: () => new Date("2026-12-17T14:30:45.678Z") });
  record.addSource({ id: "s", text: "Hello." });
  const claim = record.addClaim({ label: "x", wording: "y" });
  assert.equal(claim.made_at, "2026-12-17T14:30:45+00:00");
  assert.match(claim.id, /^c_[0-9a-f]{12}$/);
});
