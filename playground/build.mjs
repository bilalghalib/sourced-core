// Puts the TypeScript quote check (ts/sourced-quote-check.ts) into playground/index.html with its types removed,
// so the page is one file with no build step and no network. Needs Node 22.13 or newer.
//   node playground/build.mjs          rewrite index.html
//   node playground/build.mjs --check  exit 1 if index.html is out of date
import { readFileSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const BEGIN = "// BEGIN quote check (generated from ts/sourced-quote-check.ts by playground/build.mjs; do not edit here)";
const END = "// END quote check";

const ts = readFileSync(join(here, "..", "ts", "sourced-quote-check.ts"), "utf8");
const js = stripTypeScriptTypes(ts)
  .split("\n")
  .map((line) => line.trimEnd())
  .join("\n")
  .replace(/\n{3,}/g, "\n\n")
  .replace(/^export /gm, "")
  .trim();
if (js.includes("</script")) throw new Error("the quote check holds a closing script tag");

const pagePath = join(here, "index.html");
const page = readFileSync(pagePath, "utf8");
const a = page.indexOf(BEGIN);
const b = page.indexOf(END);
if (a === -1 || b === -1 || b < a) throw new Error("markers not found in playground/index.html");
const next = page.slice(0, a) + BEGIN + "\n" + js + "\n" + page.slice(b);

if (process.argv.includes("--check")) {
  if (next !== page) {
    console.error("playground/index.html is out of date: run `node playground/build.mjs`");
    process.exit(1);
  }
  console.log("playground/index.html matches ts/sourced-quote-check.ts");
} else {
  writeFileSync(pagePath, next);
  console.log("playground/index.html updated");
}
