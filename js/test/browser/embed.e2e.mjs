// Drives js/examples/embed.html in a real browser (needs Playwright):  node js/test/browser/embed.e2e.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const here = dirname(fileURLToPath(import.meta.url));
const browser = await chromium.launch();
const problems = [];

// ---- the example page, opened from disk ----
const page = await browser.newPage();
page.on("pageerror", (e) => problems.push(String(e)));
await page.goto(pathToFileURL(join(here, "..", "..", "examples", "embed.html")).href);
await page.waitForSelector("#q-nosource[data-sourced-outcome]");
const outcome = (id) => page.getAttribute(`#${id}`, "data-sourced-outcome");
const badge = (id) => page.textContent(`#${id} .sourced-badge`);
assert.equal(await outcome("q-exact"), "exact");
assert.equal(await outcome("q-same"), "normalised");
assert.equal(await outcome("q-arabic"), "normalised");
assert.equal(await outcome("q-near"), "near");
assert.match(await badge("q-near"), /I cannot promise the trees will fruit next year\./);
assert.equal(await outcome("q-missing"), "not_found");
assert.equal(await outcome("q-nosource"), "no_source");
assert.match(await badge("q-exact"), /Exact words from the source/);
assert.equal(await page.getAttribute("#q-exact .sourced-badge a", "href"), "#interview");
assert.equal(await page.locator("#q-missing .sourced-badge a").count(), 0);
// Running it again does not stack badges, and the badge is never read as part of the quote.
await page.evaluate(() => window.Sourced.checkPage());
assert.equal(await page.locator("#q-exact .sourced-badge").count(), 1);
assert.equal(await outcome("q-exact"), "exact");
await page.screenshot({ path: "/tmp/embed.png", fullPage: true });

// ---- a source at another address, and the script tag's off switch ----
const lib = readFileSync(join(here, "..", "..", "dist", "sourced-embed.js"), "utf8");
const site = await browser.newPage();
site.on("pageerror", (e) => problems.push(String(e)));
const seen = [];
await site.route("https://example.test/**", (route) => {
  const url = new URL(route.request().url());
  seen.push(url.pathname);
  if (url.pathname === "/sourced-embed.js") return route.fulfill({ contentType: "text/javascript", body: lib });
  if (url.pathname === "/talk.html") return route.fulfill({ contentType: "text/html; charset=utf-8", body: `<html><body><nav>Menu words</nav><main><p>We shipped it on Monday,\n   after two long weeks.</p><script>var x = "never said this";</` + `script></main></body></html>` });
  if (url.pathname === "/notes.txt") return route.fulfill({ contentType: "text/plain; charset=utf-8", body: "Plain notes. The budget is ten thousand dollars." });
  if (url.pathname === "/gone.html") return route.fulfill({ status: 404, body: "no" });
  if (url.pathname === "/page.html") return route.fulfill({ contentType: "text/html", body: `<!DOCTYPE html><html><head><title>t</title></head><body>
    <blockquote id="a" data-sourced-source="/talk.html">We shipped it on Monday, after two long weeks.</blockquote>
    <blockquote id="b" data-sourced-source="/talk.html">never said this</blockquote>
    <blockquote id="c" data-sourced-source="notes.txt">the budget is ten thousand dollars</blockquote>
    <blockquote id="d" data-sourced-source="/gone.html">anything</blockquote>
    <blockquote id="e" data-sourced-source="javascript:alert(1)">anything</blockquote>
    <blockquote id="f" data-sourced-source="/talk.html">Menu words</blockquote>
    <script src="/sourced-embed.js" data-sourced-badge="off"></` + `script></body></html>` });
  return route.fulfill({ status: 404, body: "" });
});
const events = [];
await site.exposeFunction("noteEvent", (id, o) => events.push([id, o]));
await site.addInitScript(() => document.addEventListener("sourced:checked", (e) => window.noteEvent(e.target.id, e.detail.outcome)));
await site.goto("https://example.test/page.html");
await site.waitForSelector("#f[data-sourced-outcome]");
const got = Object.fromEntries(await Promise.all(["a", "b", "c", "d", "e", "f"].map(async (id) => [id, await site.getAttribute(`#${id}`, "data-sourced-outcome")])));
assert.deepEqual(got, { a: "exact", b: "not_found", c: "normalised", d: "no_source", e: "no_source", f: "not_found" });
assert.equal(await site.locator(".sourced-badge").count(), 0, "badges are off");
assert.equal(events.length, 6);
assert.equal(seen.filter((p) => p === "/talk.html").length, 1, "a source used by three quotes is fetched once");

// A missing section must never earn a badge from matching words elsewhere on the page.
// A fresh pass must retry failed URLs, and a changed source must replace the old result.
let pass = 0;
const refs = [];
await site.route("https://example.test/revision.html", (route) => {
  refs.push(route.request().headers().referer);
  pass++;
  if (pass === 1) return route.fulfill({ status: 503, body: "retry" });
  return route.fulfill({ contentType: "text/html", body: pass === 2
    ? '<main><p id="mentor">I could mentor online.</p></main>'
    : '<main><p id="mentor">The programme closed.</p></main>' });
});
const results = await site.evaluate(async () => {
  const root = document.createElement("section");
  document.body.append(root);
  root.innerHTML = '<blockquote data-sourced-source="/talk.html#missing">We shipped it on Monday, after two long weeks.</blockquote>'
    + '<blockquote data-sourced-source="/revision.html#mentor">I could mentor online.</blockquote>';
  const check = async (badges) => (await window.Sourced.checkPage(root, {badges})).map(r => r.outcome);
  const initial = await check(true);
  const retry = await check(true);
  const text = root.lastElementChild.querySelector(".sourced-badge").textContent;
  const changed = await check(false);
  return { initial, retry, text, changed, badges: root.querySelectorAll(".sourced-badge").length };
});
assert.deepEqual(results.initial, ["no_source", "no_source"]);
assert.deepEqual(results.retry, ["no_source", "exact"]);
assert.match(results.text, /Check the meaning in context/);
assert.deepEqual(results.changed, ["no_source", "not_found"]);
assert.equal(results.badges, 0, "a recheck with badges disabled removes the previous result");
assert.deepEqual(refs, [undefined, undefined, undefined], "source requests omit the reading page's URL");

assert.deepEqual(problems, []);
await browser.close();
console.log("embed: all checks passed");
