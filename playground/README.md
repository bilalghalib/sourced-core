# Playground

`index.html` is one page with no dependencies and no network calls. Open it from disk, or put it on any static
host. It runs the JavaScript library in `js/`, placed inline.

Choose **Try the mentoring example** for a scripted walk-through. A fictional reviewer accepts an
incorrect inference from an exact quote, then corrects it. The roster and the invitation linked through
it need review. An independent language entry stays current. The same roster decision copied without
its dependency also stays current, which is a limitation. A scripted review cannot be offered as your own.
Use **This asks the wrong question** on a reading to record a `wrong_goal` review, suspend the offer and
flag dependent plans. You can leave the question open. This runs locally without a model and
does not measure human judgement. Earlier examples keep their own IDs and history.

To try your own example, use fictional material.

1. Paste a source.
2. Paste a quote and see the quote check.
3. Write what you take the quote to mean. It is a guess until you say yes, correct it, say it is not true, or
   take it back. Something that rests on a claim goes out of date when the claim changes.
4. Offer a claim. The other person sees your name and topic. They ask, you check the preview and choose
   whether to share. The release carries the wording, review state, polarity and selected quotes. The
   surrounding text and local source identifiers stay on your device. Recreate offers made with older builds.
   Changes to source text, reviews or permissions require a fresh offer. The receiving app logs the card
   as opened, even if it arrived in the background. It makes no claim about what anyone read or learned.

Anyone with the final link can read and forward the contents. A withdrawal stops future releases from
that record. It cannot recall links already shared. The receiver needs to open the release in the same
browser profile they used to ask. This check protects the local workflow, not the contents of the link.
Use made-up data for "Add a second person". Anyone with access to the browser profile can switch names.

Each person's record is kept in the browser's local storage (`sourced-playground:record:<name>`), in the
`sourced-record` shape, and the downloaded file loads into Python with `Store.import_record`.

What it does not do: find the right person to offer to. The links are not encrypted or signed.

The library inside the page is generated. After changing `ts/` or `js/src/`, run `node js/build.mjs`.
`node js/test/browser/playground.e2e.mjs` drives the page in a real browser (needs Playwright).
