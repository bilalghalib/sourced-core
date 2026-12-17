# Playground

`index.html` is one page with no dependencies and no network calls. Open it from disk, or put it on any static
host. It runs the JavaScript library in `js/`, placed inline.

1. Paste a source.
2. Paste a quote and see the quote check.
3. Write what you take the quote to mean. It is a guess until you say yes, correct it, say it is not true, or
   take it back. Something that rests on a claim goes out of date when the claim changes.
4. Offer a claim to someone else. They see its topic only. They ask, you say yes, and only then do the wording
   and the exact quote reach them. Each step is a link; what it carries sits after the `#`, which a browser does
   not send to a server. Two people can also be played in one browser with "Add a second person".

Each person's record is kept in the browser's local storage (`sourced-playground:record:<name>`), in the
`sourced-record` shape, and the downloaded file loads into Python with `Store.import_record`.

What it does not do: find the right person to offer to. The links are not encrypted or signed.

The library inside the page is generated. After changing `ts/` or `js/src/`, run `node js/build.mjs`.
`node js/test/browser/playground.e2e.mjs` drives the page in a real browser (needs Playwright).
