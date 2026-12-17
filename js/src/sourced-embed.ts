/**
 * Quote checking for any web page, from one script tag.
 *
 *   <blockquote data-sourced-source="#interview">I can meet Friday this week.</blockquote>
 *   ...
 *   <div id="interview">the full text the quote is taken from</div>
 *   <script src="sourced-embed.js" defer></script>
 *
 * `data-sourced-source` names where the words should be found: `#id` for an element on the same page, or the
 * address of a page or text file. The script runs the Sourced quote check in the reader's browser and puts a
 * short line under the quote: exact words, same words, close (with what the source really says), or not found.
 *
 * It stores no reader history. When the source is another address, the reader's browser requests that
 * address, as it would fetch a picture; a source on another site must allow that (CORS) or it cannot be read.
 *
 * On the script tag: `data-sourced-badge="off"` leaves the page's look alone and only sets
 * `data-sourced-outcome` on each quote and fires a `sourced:checked` event on it.
 */

import { checkQuote } from "../../ts/sourced-quote-check.ts";

export interface PageCheck {
  element: Element;
  outcome: "exact" | "normalised" | "stitched" | "near" | "not_found" | "no_source";
  sourceSays: string;
  detail: string;
}

const EMBED_MAX_SOURCE_BYTES = 2_000_000;
const EMBED_FETCH_MS = 10_000;
const EMBED_STYLE_ID = "sourced-embed-style";
const EMBED_WORDS: Record<string, string> = {
  exact: "Exact words from the source. Check the meaning in context.",
  normalised: "Text matches after normalisation. Check the meaning in context.",
  stitched: "Words from separate passages. Check what was left out.",
  near: "Close, but the source says:",
  not_found: "These words were not found in the source",
  no_source: "The source could not be read, so this quote is not checked",
};
const EMBED_CSS = `
.sourced-badge{display:block;margin:.4em 0 0;font:500 .82em/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;color:#1f6b3a;font-style:normal;text-align:start}
.sourced-badge::before{content:"\\2713\\00a0"}
.sourced-badge.sourced-near{color:#8a5a00}.sourced-badge.sourced-near::before{content:"\\2248\\00a0"}
.sourced-badge.sourced-not_found{color:#9a2a22}.sourced-badge.sourced-not_found::before{content:"\\2715\\00a0"}
.sourced-badge.sourced-no_source{color:#5e5b55}.sourced-badge.sourced-no_source::before{content:"?\\00a0"}
.sourced-badge q{font-style:italic}
.sourced-badge a{color:inherit}
@media (prefers-color-scheme:dark){.sourced-badge{color:#8fd6a6}.sourced-badge.sourced-near{color:#f0c76a}.sourced-badge.sourced-not_found{color:#f2a199}.sourced-badge.sourced-no_source{color:#a9a69e}}
`;

function oneSpace(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** The words of a quote element, without its attribution line or anything this script added. */
function quoteWords(el: Element): string {
  const clone = el.cloneNode(true) as Element;
  clone.querySelectorAll(".sourced-badge, [data-sourced-skip], cite, footer, figcaption, script, style").forEach((n) => n.remove());
  return oneSpace(clone.textContent ?? "");
}

function readableText(root: Element | Document | null): string {
  if (!root) return "";
  const clone = root.cloneNode(true) as Element;
  clone.querySelectorAll?.("script, style, noscript, template, .sourced-badge").forEach((n) => n.remove());
  return oneSpace(clone.textContent ?? "");
}

type SourceCache = Map<string, Promise<string>>;

async function fetchSource(address: URL): Promise<string> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), EMBED_FETCH_MS);
  try {
    const res = await fetch(address.href.split("#")[0], { credentials: "omit", referrerPolicy: "no-referrer", redirect: "follow", signal: stop.signal });
    if (!res.ok) throw new Error(`the source answered ${res.status}`);
    const body = await res.text();
    if (body.length > EMBED_MAX_SOURCE_BYTES) throw new Error("the source is too large to check here");
    const type = res.headers.get("content-type") ?? "";
    if (/html|xml/i.test(type) || /^\s*<(!doctype|html)/i.test(body)) {
      const doc = new DOMParser().parseFromString(body, "text/html");
      const id = decodeURIComponent(address.hash.slice(1).split(":~:")[0]);
      const part = id ? doc.getElementById(id) : null;
      // A match elsewhere on this page is not evidence for a missing section.
      if (id && !part) throw new Error("the named section could not be found");
      return readableText(part ?? doc.querySelector("main, article") ?? doc.body);
    }
    if (address.hash && !address.hash.startsWith("#:~:")) throw new Error("cannot locate a named section in plain text");
    return oneSpace(body);
  } finally {
    clearTimeout(timer);
  }
}

/** The text a `data-sourced-source` value points at. Throws when it cannot be read. */
async function sourceText(value: string, doc: Document, fetched: SourceCache): Promise<string> {
  const where = value.trim();
  if (!where) throw new Error("no source was named");
  if (where.startsWith("#")) {
    const el = doc.getElementById(decodeURIComponent(where.slice(1)));
    if (!el) throw new Error(`nothing on this page has the id ${where}`);
    const text = el instanceof HTMLTemplateElement ? oneSpace(el.content.textContent ?? "") : readableText(el);
    if (!text) throw new Error("the source is empty");
    return text;
  }
  const address = new URL(where, doc.baseURI);
  if (address.protocol !== "http:" && address.protocol !== "https:") throw new Error("the source must be a web address or an #id on this page");
  const key = address.href;
  if (!fetched.has(key)) fetched.set(key, fetchSource(address));
  const text = await fetched.get(key)!;
  if (!text) throw new Error("the source is empty");
  return text;
}

function sourceLink(value: string, doc: Document, words: string): string | null {
  const where = value.trim();
  if (where.startsWith("#")) return where;
  try {
    const address = new URL(where, doc.baseURI);
    if (address.protocol !== "http:" && address.protocol !== "https:") return null;
    // A text fragment asks the browser to scroll to the words and mark them, where it knows how.
    const tokens = words.split(" ");
    const target = tokens.length > 8 ? `${encodeURIComponent(tokens.slice(0, 4).join(" "))},${encodeURIComponent(tokens.slice(-4).join(" "))}` : encodeURIComponent(words);
    return address.hash ? address.href : `${address.href}#:~:text=${target.replace(/-/g, "%2D")}`;
  } catch {
    return null;
  }
}

function showBadge(el: Element, check: PageCheck, link: string | null): void {
  const doc = el.ownerDocument;
  if (!doc.getElementById(EMBED_STYLE_ID)) {
    const style = doc.createElement("style");
    style.id = EMBED_STYLE_ID;
    style.textContent = EMBED_CSS;
    doc.head.append(style);
  }
  el.querySelectorAll(":scope > .sourced-badge").forEach((n) => n.remove());
  const badge = doc.createElement("span");
  badge.className = `sourced-badge sourced-${check.outcome}`;
  badge.setAttribute("data-sourced-skip", "");
  badge.append(EMBED_WORDS[check.outcome]);
  if (check.outcome === "near" && check.sourceSays) {
    const said = doc.createElement("q");
    said.textContent = check.sourceSays;
    said.setAttribute("dir", "auto");
    badge.append(" ", said);
  }
  if (link && check.outcome !== "no_source" && check.outcome !== "not_found") {
    const a = doc.createElement("a");
    a.href = link;
    a.textContent = "see the source";
    badge.append(" (", a, ")");
  }
  el.append(badge);
}

async function checkOne(el: Element, showBadges: boolean, fetched: SourceCache): Promise<PageCheck> {
  const doc = el.ownerDocument;
  const where = el.getAttribute("data-sourced-source") ?? "";
  const words = quoteWords(el);
  let check: PageCheck;
  try {
    const source = await sourceText(where, doc, fetched);
    const res = checkQuote(source, words);
    check = { element: el, outcome: res.outcome, sourceSays: res.quotes.map((q) => q.text).join(" … "), detail: res.diff };
  } catch (err) {
    check = { element: el, outcome: "no_source", sourceSays: "", detail: err instanceof Error ? err.message : String(err) };
  }
  el.setAttribute("data-sourced-outcome", check.outcome);
  if (showBadges) showBadge(el, check, sourceLink(where, doc, check.sourceSays || words));
  else el.querySelectorAll(":scope > .sourced-badge").forEach((n) => n.remove());
  el.dispatchEvent(new CustomEvent("sourced:checked", { bubbles: true, detail: { outcome: check.outcome, sourceSays: check.sourceSays, detail: check.detail } }));
  return check;
}

/** Check every quote under `root` that names a source. Safe to call again after the page changes. */
export function checkPage(root: ParentNode = document, options: { badges?: boolean } = {}): Promise<PageCheck[]> {
  const showBadges = options.badges ?? true;
  // Share in-flight requests in this pass only. A later check must retry failures
  // and give the browser a chance to see a changed source.
  const fetched: SourceCache = new Map();
  return Promise.all(Array.from(root.querySelectorAll("[data-sourced-source]"), (el) => checkOne(el, showBadges, fetched)));
}

function startEmbed(): void {
  if (typeof document === "undefined") return;
  const tag = document.currentScript;
  const badges = !(tag && tag.getAttribute("data-sourced-badge") === "off");
  const run = () => { checkPage(document, { badges }); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run, { once: true });
  else run();
}
