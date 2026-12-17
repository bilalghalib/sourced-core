# Playground

`index.html` is one page with no dependencies and no network calls. Open it from disk, or put it on any static
host. A person pastes a source, pastes a quote, sees the quote check (the same one as `ts/sourced-quote-check.ts`),
writes what they take the quote to mean, and says yes to it, corrects it or takes it back. The record is kept in
the browser's local storage under the key `sourced-playground-v1`, and can be downloaded as JSON.

It is a way to try the idea by hand. It is not the library: there is no SQLite file, no staleness of plans built
on a claim, no apps and no sharing. For those, use the Python package.

The quote check inside the page is generated from the TypeScript file. After changing that file, run
`node playground/build.mjs` (Node 22.13 or newer). `tests/test_playground.py` fails when the page is out of date.
