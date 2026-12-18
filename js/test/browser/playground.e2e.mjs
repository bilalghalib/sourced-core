// Drives the playground page in a real browser. Not part of `node --test`, because it needs Playwright:
//   node js/test/browser/playground.e2e.mjs
// Two separate browser profiles play Amal and Bilal and pass links to each other; then one profile plays both.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const { chromium } = createRequire(import.meta.url)("playwright");
const page_url = pathToFileURL(join(dirname(fileURLToPath(import.meta.url)), "..", "..", "..", "playground", "index.html")).href;
const browser = await chromium.launch();
const problems = [];
const requests = [];

async function person(context, name, url = page_url) {
  const page = await context.newPage();
  page.on("pageerror", (e) => problems.push(`${name}: ${e}`));
  page.on("console", (m) => { if (m.type() === "error") problems.push(`${name}: ${m.text()}`); });
  page.on("request", (r) => { if (!r.url().startsWith("file:") && !r.url().startsWith("blob:")) requests.push(r.url()); });
  await page.goto(url);
  if (await page.isVisible("#who-start")) {
    await page.fill("#who-name", name);
    await page.click("#who-start button");
  }
  return page;
}

async function keepClaim(page, source, quote, wording, topic) {
  if (await page.isVisible("#source-new")) await page.click("#source-new");
  await page.fill("#source-title", "Notes");
  await page.fill("#source-text", source);
  await page.click("#source-form button[type=submit]");
  await page.fill("#quote-text", quote);
  await page.click("#quote-form button[type=submit]");
  await page.fill("#claim-wording", wording);
  await page.fill("#claim-topic", topic);
  await page.click("#result form button[type=submit]");
}

const linkIn = (page, selector) => page.locator(`${selector} .linkbox input`).last().inputValue();

// ---- two browsers, links carried by hand ----
const amalBrowser = await browser.newContext({ viewport: { width: 420, height: 900 } });
const bilalBrowser = await browser.newContext({ viewport: { width: 1100, height: 900 } });
const amal = await person(amalBrowser, "Amal");

await keepClaim(amal, "Week 3 lecture. Consent must be freely given, specific, informed and unambiguous. Next week: data transfers.",
  "consent must be freely given, specific, informed and unambiguous", "The four tests for valid consent", "consent");
assert.equal(await amal.textContent("#record .tag"), "A guess, not reviewed");
assert.equal(await amal.locator('#record button:has-text("Offer this to someone")').count(), 0, "a guess cannot be offered");
await amal.click('#record button:has-text("Yes, that is right")');
await amal.click('#record button:has-text("Offer this to someone")');
const offerLink = await linkIn(amal, "#others [data-offer]");
assert.match(offerLink, /#sourced1\./);
const offerPayload = Buffer.from(offerLink.split("#sourced1.")[1], "base64url").toString("utf8");
for (const hidden of ["freely", "four tests", "Week 3", "lecture"]) assert.ok(!offerPayload.includes(hidden), `the offer link must not carry "${hidden}"`);
assert.ok(offerPayload.includes("consent") && offerPayload.includes("Amal"));

const bilal = await person(bilalBrowser, "Bilal", offerLink);
assert.equal(await bilal.evaluate(() => location.hash), "", "the link's message is cleared from the address bar");
assert.match(await bilal.textContent("#others [data-seen] .wording"), /Amal has something about: consent/);
assert.ok(!(await bilal.textContent("body")).includes("freely given"), "no words before both say yes");
await bilal.click('#others button:has-text("Ask to see it")');
const askLink = await linkIn(bilal, "#others [data-seen]");

await amal.fill("#code-text", askLink);
await amal.click("#code-form button");
assert.match(await amal.textContent("#others [data-offer]"), /Bilal asks to see this/);
const preview = await amal.textContent("#others [data-preview]");
assert.match(preview, /The four tests for valid consent/);
assert.match(preview, /Consent must be freely given/);
assert.doesNotMatch(preview, /Week 3|Next week/);
await amal.click('#others button:has-text("Yes, share it with Bilal")');
const releaseLink = await linkIn(amal, "#others [data-offer]");
const releasePayload = Buffer.from(releaseLink.split("#sourced1.")[1], "base64url").toString("utf8");
for (const privateText of ["Week 3", "Next week", "source-1"]) assert.ok(!releasePayload.includes(privateText));

await bilal.goto("about:blank");
await bilal.goto(releaseLink);
const got = await bilal.textContent("#others [data-seen]");
assert.match(got, /The four tests for valid consent/);
assert.match(got, /Consent must be freely given, specific, informed and unambiguous/);
assert.match(got, /The app opened this card/);
assert.equal(await bilal.isVisible("#record-section"), false, "what Bilal met is not in Bilal's record as a claim");
const bilalRecord = await bilal.evaluate(() => JSON.parse(localStorage.getItem("sourced-playground:record:Bilal")));
assert.equal(bilalRecord.claims.length, 0);
assert.equal(bilalRecord.encounters.length, 1);
assert.equal(bilalRecord.encounters[0].thing_is, "representation");
assert.equal(bilalRecord.encounters[0].act, "opened");

// A stranger who gets hold of the last link cannot take it in as someone else.
const carla = await person(await browser.newContext(), "Carla", releaseLink);
assert.match(await carla.textContent("#notice"), /shared with Bilal/);
assert.ok(!(await carla.textContent("#others")).includes("four tests"));

// Receiving an offer does not mean this profile asked for it.
const unasked = await person(await browser.newContext(), "Bilal", offerLink);
await unasked.goto("about:blank");
await unasked.goto(releaseLink);
assert.match(await unasked.textContent("#notice"), /have not asked/);
assert.doesNotMatch(await unasked.textContent("#others"), /four tests/);

// A damaged link says so and changes nothing.
await bilal.fill("#code-text", releaseLink.slice(0, -40));
await bilal.click("#code-form button");
assert.match(await bilal.textContent("#notice"), /damaged|not a Sourced/);

// ---- taking it back stops the second yes ----
await keepClaim(amal, "My number is on the class list. Please do not pass it on.", "Please do not pass it on.", "Does not want her number shared", "contact");
await amal.click('#record [data-claim]:first-child button:has-text("Yes, that is right")');
await amal.click('#record [data-claim]:first-child button:has-text("Offer this to someone")');
const offer2 = await linkIn(amal, "#others [data-offer]:first-of-type");
await bilal.goto("about:blank");
await bilal.goto(offer2);
await bilal.click('#others button:has-text("Ask to see it")');
await amal.fill("#code-text", await linkIn(bilal, "#others [data-seen]:first-of-type"));
await amal.click("#code-form button");
await amal.click('#record [data-claim]:first-child button:has-text("Take it back")');
assert.equal(await amal.textContent("#record [data-claim]:first-child .tag"), "Taken back");
assert.equal(await amal.locator('#others button:has-text("Yes, share it with Bilal")').count(), 0);
assert.match(await amal.textContent("#others [data-offer]:first-of-type"), /taken back/);
assert.equal(await amal.locator('#others [data-offer]:first-of-type :text("You said yes to Bilal")').count(), 0);

// ---- a correction makes what rests on it go out of date ----
await amal.click('#record [data-claim]:last-child button:has-text("Add something that rests on this")');
await amal.fill('#record [data-claim]:last-child input[aria-label="Something that rests on this"]', "Use these four tests in the essay");
await amal.click('#record [data-claim]:last-child button:has-text("Keep it")');
const consent = '#record [data-claim]:has(.topic:text-is("About: consent"))';
await amal.click(`${consent} button:has-text("Correct the wording")`);
await amal.fill(`${consent} input[aria-label="Corrected wording"]`, "Four tests, all of which must hold");
await amal.click(`${consent} button:has-text("Keep the correction")`);
assert.equal(await amal.textContent('#record [data-claim]:has(.topic:text-is("About: plan")) .tag'), "Out of date: what it rests on changed");
assert.equal(await amal.textContent(`${consent} .wording`), "Four tests, all of which must hold");
assert.equal(await amal.locator("#others [data-offer] .linkbox").count(), 0, "obsolete releases are not offered for forwarding");

// ---- the record survives a reload, and the downloaded file is a sourced-record ----
await amal.reload();
assert.equal(await amal.locator("#record [data-claim]").count(), 3);
const exported = await amal.evaluate(() => JSON.parse(localStorage.getItem("sourced-playground:record:Amal")));
assert.equal(exported.format, "sourced-record");
assert.equal(exported.reviews.length, 4);

// ---- one browser, two people, no links ----
const shared = await browser.newContext();
const one = await person(shared, "Noor");
await keepClaim(one, "I know how to graft apple trees.", "I know how to graft apple trees.", "Can teach apple grafting", "grafting");
await one.click('#record button:has-text("Yes, that is right")');
await one.click('#record button:has-text("Offer this to someone")');
await one.click("#who-add");
await one.fill("#who-name", "Sami");
await one.click("#who-start button");
assert.equal(await one.isVisible("#record-section"), false, "the second person starts with an empty record");
assert.match(await one.textContent("#others"), /Noor has something about: grafting/);
await one.click('#others button:has-text("Ask to see it")');
await one.selectOption("#who-select", "Noor");
await one.click('#others button:has-text("Yes, share it with Sami")');
await one.selectOption("#who-select", "Sami");
assert.match(await one.textContent("#others"), /Can teach apple grafting/);

// ---- a question is where people find each other ----
const huda = await person(await browser.newContext({ viewport: { width: 420, height: 900 } }), "Huda");
assert.match(await huda.textContent("#question-text"), /one thing you learned this week/);
await huda.click("#question-change");
await huda.fill("#question-new", "What from the week 3 lecture do you still not understand?");
await huda.click('#question button:has-text("Use this question")');
await huda.fill("#answer-text", "I still cannot tell legitimate interest apart from consent.");
await huda.check("#answer-open");
await huda.click('#question button:has-text("Keep my answer")');
assert.equal(await huda.textContent("#record .tag"), "You said yes");
assert.match(await huda.textContent("#board"), /You/);
const questionLink = await huda.locator('#question input[aria-label^="Send the question"]').inputValue();
const boardLink = await huda.locator('#question input[aria-label^="Send the board"]').inputValue();
const boardPayload = Buffer.from(boardLink.split("#sourced1.")[1], "base64url").toString("utf8");
assert.ok(boardPayload.includes("Huda") && boardPayload.includes("week 3 lecture"));
for (const hidden of ["legitimate", "consent", "My answer"]) assert.ok(!boardPayload.includes(hidden), `the board link must not carry "${hidden}"`);

const idris = await person(await browser.newContext(), "Idris", questionLink);
assert.match(await idris.textContent("#question-text"), /week 3 lecture/);
assert.match(await idris.textContent("#question"), /Nobody yet/);
await idris.fill("#answer-text", "Legitimate interest needs a balancing test, I think I can explain it.");
await idris.click('#question button:has-text("Keep my answer")');
assert.equal(await idris.locator("#board [data-board]").count(), 0, "an answer kept without the tick is on no board");
assert.equal(await idris.locator("#others [data-offer]").count(), 0);

await idris.goto("about:blank");
await idris.goto(boardLink);
assert.equal(await idris.textContent("#board [data-board] > div"), "Huda");
assert.ok(!(await idris.textContent("body")).includes("cannot tell"), "the board shows a name and no answer");
await idris.click('#board button:has-text("Ask to see their answer")');
await huda.fill("#code-text", await linkIn(idris, "#others [data-seen]"));
await huda.click("#code-form button");
await huda.click('#others button:has-text("Yes, share it with Idris")');
await idris.goto("about:blank");
await idris.goto(await linkIn(huda, "#others [data-offer]"));
assert.match(await idris.textContent("#others [data-seen]"), /I still cannot tell legitimate interest apart from consent\./);
assert.match(await idris.textContent("#board"), /Said yes to you/);

// Idris decides later to be on the board too. His link reaches Huda, and the board she passes on has both.
await idris.click("#answer-open-later");
await huda.fill("#code-text", await linkIn(idris, "#others [data-offer]"));
await huda.click("#code-form button");
assert.equal(await huda.locator("#board [data-board]").count(), 2);
const board2 = await huda.locator('#question input[aria-label^="Send the board"]').inputValue();
assert.ok(!Buffer.from(board2.split("#sourced1.")[1], "base64url").toString("utf8").includes("balancing"));
const jana = await person(await browser.newContext(), "Jana", board2);
assert.deepEqual((await jana.locator("#board [data-board] > div:first-child").allTextContents()).sort(), ["Huda", "Idris"]);
assert.match(await jana.textContent("#notice"), /2 people open/);
assert.ok(!(await jana.textContent("body")).includes("balancing"));
await huda.reload();
assert.match(await huda.textContent("#question-text"), /week 3 lecture/, "the question survives a reload");
await huda.screenshot({ path: process.env.SHOT_DIR ? join(process.env.SHOT_DIR, "playground-question.png") : "/tmp/playground-question.png", fullPage: true });
for (const p of [huda, idris, jana]) assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "no sideways scroll");

// ---- the guided example: evidence, interpretation, correction, and what the correction changes ----
const guestContext = await browser.newContext({ viewport: { width: 420, height: 900 } });
const guest = await guestContext.newPage();
guest.on("pageerror", (e) => problems.push(`guest: ${e}`));
guest.on("console", (m) => { if (m.type() === "error") problems.push(`guest: ${m.text()}`); });
await guest.goto(page_url);
await guest.click("#guide-first");
assert.match(await guest.textContent('#guide [data-beat="1"]'), /I may leave Beirut this year.*I could still mentor the team online/s);
assert.equal(await guest.locator("#guide [data-beat]").count(), 1);
await guest.click("#guide-next");
assert.equal(await guest.textContent('#guide [data-beat="2"] .tag'), "A guess, not reviewed");
await guest.click("#guide-next");
const guideStatus = suffix => guest.textContent(`#guide [data-guide-claim="guide-mentor-v1-${suffix}"] .tag`);
assert.equal(await guideStatus("roster"), "Current in the record");
assert.equal(await guideStatus("copy"), "Current in the record");
await guest.reload();
assert.equal(await guest.locator("#guide [data-beat]").count(), 4, "the example picks up where it was after a reload");
await guest.click("#guide-next");
assert.match(await guest.textContent('#guide [data-beat="4"] .wording:not(.struck)'), /Open to mentoring online/);
assert.equal(await guideStatus("roster"), "Needs review");
assert.equal(await guideStatus("plan"), "Needs review");
assert.equal(await guideStatus("language"), "Current in the record");
assert.equal(await guideStatus("copy"), "Still current · missed by the correction");
await guest.reload();
assert.equal(await guideStatus("plan"), "Needs review");
assert.equal(await guideStatus("copy"), "Still current · missed by the correction");
assert.equal(await guest.locator("#guide-next").count(), 0);
// The same things are in the record itself, not only in the walk-through.
assert.equal(await guest.textContent('#record [data-claim="guide-mentor-v1-plan"] .tag'), "Out of date: what it rests on changed");
assert.equal(await guest.textContent('#record [data-claim="guide-mentor-v1-copy"] .tag'), "Scripted review");
const guestRecord = await guest.evaluate(() => JSON.parse(localStorage.getItem("sourced-playground:record:Me")));
assert.ok(guestRecord.reviews.every(r => r.who === "Fictional reviewer"));
assert.deepEqual(guestRecord.reviews.map((r) => r.decision), ["confirmed", "confirmed", "confirmed", "confirmed", "confirmed", "corrected"]);
assert.equal(await guest.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "no sideways scroll");
await guest.screenshot({ path: process.env.SHOT_DIR ? join(process.env.SHOT_DIR, "playground-guide.png") : "/tmp/playground-guide.png", fullPage: false });
await guest.locator("#h-guide").scrollIntoViewIfNeeded();
await guest.locator("#guide-section").screenshot({ path: "/tmp/playground-guide-section.png" });

assert.equal(await guest.locator('#record button:has-text("Offer this to someone")').count(), 0, "a scripted yes cannot stand in for the visitor");
// Overriding the walk-through from the actual record must never be undone on reload.
const item = guest.locator('#record [data-claim="guide-mentor-v1-reading"]');
await item.getByRole("button", { name: "Correct the wording", exact: true }).click({timeout: 3000});
await item.getByLabel("Corrected wording").fill("Ask the mentor first");
await item.getByRole("button", { name: "Keep the correction" }).click();
await guest.reload();
assert.match(await guest.textContent("#guide"), /You changed a demo entry/);
assert.equal(await item.locator(".wording").first().textContent(), "Ask the mentor first");
assert.equal(await guest.locator("#guide-next").count(), 0);

// The visitor can object to the question itself. That decision also suspends a pending offer.
await item.getByRole("button", { name: "Offer this to someone" }).click();
assert.equal(await guest.locator("#others [data-offer] .linkbox").count(), 1);
await item.getByRole("button", { name: "This asks the wrong question" }).click();
await guest.reload();
assert.equal(await item.locator(".tag").textContent(), "You questioned the goal");
assert.equal(await guest.locator("#others [data-offer] .linkbox").count(), 0);
assert.equal(await item.getByRole("button", { name: "Offer this to someone" }).count(), 0);
assert.equal(await guest.evaluate(() => JSON.parse(localStorage.getItem("sourced-playground:record:Me")).reviews.at(-1).decision), "wrong_goal");

// ---- pasted markup stays text ----
await keepClaim(one, '<img src=x onerror="document.title=1"> <b>bold</b> words here', "words here", "<script>document.title=2<\/script>", "<i>x</i>");
assert.equal(await one.evaluate(() => document.querySelectorAll("#app img, #app b, #app i, #app script").length), 0);
assert.equal(await one.title(), "Sourced playground");

await amal.screenshot({ path: process.env.SHOT_DIR ? join(process.env.SHOT_DIR, "playground-amal.png") : "/tmp/playground-amal.png", fullPage: true });
await bilal.goto("about:blank");
await bilal.goto(releaseLink.split("#")[0]);
await bilal.screenshot({ path: process.env.SHOT_DIR ? join(process.env.SHOT_DIR, "playground-bilal.png") : "/tmp/playground-bilal.png", fullPage: true });
for (const p of [amal, bilal, one]) assert.equal(await p.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, "no sideways scroll");

assert.deepEqual(requests, [], "the page makes no network requests");
assert.deepEqual(problems, [], "no errors in the page");
await browser.close();
console.log("playground: all checks passed");
