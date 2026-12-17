// The built files are what people load, so they are tested as built.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

test("the ES module build works", async () => {
  const lib = await import("../dist/sourced.js");
  const record = new lib.SourcedRecord();
  record.addSource({ id: "s", text: "I cannot promise anything." });
  assert.equal(record.cutQuote("s", "I can").outcome, "near");
  assert.equal(lib.checkQuote("I can meet Friday.", "I can meet Friday.").outcome, "exact");
  assert.equal(typeof lib.makeOffer, "function");
});

test("the script-tag build sets window.Sourced and nothing else", () => {
  const code = readFileSync(new URL("../dist/sourced.global.js", import.meta.url), "utf8");
  const sandbox: Record<string, unknown> = { TextEncoder, TextDecoder, crypto: globalThis.crypto, btoa, atob, console };
  sandbox.globalThis = sandbox;
  const before = new Set(Object.keys(sandbox));
  vm.runInNewContext(code, sandbox);
  assert.deepEqual(Object.keys(sandbox).filter((k) => !before.has(k)), ["Sourced"]);
  const S = sandbox.Sourced as any;
  const record = new S.SourcedRecord();
  record.addSource({ id: "s", text: "قَالَ الْمُعَلِّمُ إِنَّ الصَّبْرَ مِفْتَاحُ الْفَرَجِ." });
  assert.equal(record.cutQuote("s", "قال المعلم").outcome, "normalised");
});
