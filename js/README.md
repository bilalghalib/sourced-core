# Sourced in JavaScript

The Sourced record and quote check for the browser (and Node 22+). It keeps the same rules as the Python
library, and the two read and write the same record file.

Nothing here is on npm. Load a file from `dist/`.

## In a page

```html
<script src="sourced.global.js"></script>
<script>
  const record = new Sourced.SourcedRecord({ storage: Sourced.browserStorage("my-record") });
  record.addSource({ id: "chat-1", text: "I can meet Friday this week." });
  const quote = record.cutQuote("chat-1", "I can meet Friday this week.").quotes[0];

  const guess = record.addClaim({ label: "availability", quotes: [quote.id], wording: "Fridays work for me" });
  record.listClaims();                     // [] : a guess is not something the record says
  record.review(guess.id, "bilal", "person", "corrected", "This Friday only");
  record.listClaims()[0].standing_wording; // "This Friday only"
</script>
```

As a module: `import { SourcedRecord, checkQuote } from "./sourced.js"`.

`browserStorage(key)` keeps the record in localStorage, which holds a few megabytes. For more, pass your own
`{ load, save }`.

## One record, two languages

```js
const data = record.exportRecord();                // plain data, "sourced-record" version 1
const again = Sourced.SourcedRecord.fromRecord(data);
```

```python
store.import_record(json.load(open("sourced-record.json")))   # into an empty Store
json.dump(store.export_record(), open("sourced-record.json", "w"))
```

Positions in the file count whole characters, as Python does, so an emoji in a source does not shift a quote.

## Two people

`makeOffer`, `makeAsk`, `makeRelease` and `receiveRelease` are the both-say-yes handshake the playground uses.
`makeQuestion` and `makeBoard` are how people find each other first: a question is the shared topic, and its board
lists who is open on it without any of their answers. A board travels as a link; there is no hosted board yet.
An offer carries the sender's display name, topic, a fingerprint and message metadata. A topic alone can
reveal personal information. Keep the claim and any sensitive details out of it.

Use `previewOffer(record, offer, keep)` locally to show the sender the card. Check the selected words
for missing qualifications. `makeRelease` rechecks the record and offer when the sender agrees. The card
includes the claim wording, label, polarity, review state, sender and the selected excerpts. It leaves
`before`, `after` and `source` empty for compatibility with v1 readers. The original source ID and surrounding
passages stay in the local record.
Keep the entire `OfferKeep` object private. Its local revision covers the source text, latest review and
sharing permission, including cited claims. Changes require a fresh offer even if the quote survives.
Recreate pending offers from older builds without this revision. Give each claim a separate public topic
and wording. A label alone may contain a correction, so the exchange refuses label-only claims.

On receipt, `opened` describes the app opening the card. It can happen in the background. An application
needs separate evidence before saying that someone read, endorsed or learned anything from the card.

A release link is readable by anyone who has it. Display names are self-reported. A matching fingerprint
checks consistency with the offer, without authenticating the sender or confirming the claim's truth.
Withdrawing a claim cannot recall an existing link. Applications should check for a local ask before
accepting a release, as the playground does. The library does not store asks on the reader's behalf.

## Checking quotes on any web page

```html
<blockquote data-sourced-source="#interview">I can meet Friday this week.</blockquote>
<div id="interview">the full text the quote is taken from</div>
<script src="sourced-embed.js" defer></script>
```

`data-sourced-source` is `#id` for an element on the page, or the address of a page or text file. Under each
quote the script reports a text match. It cannot decide whether the inference follows. A missing section
in a URL such as `/transcript.html#interview` leaves the quotation unchecked, even if it occurs elsewhere.
A URL makes a request from the reader’s browser to the source host. Use an on-page ID for a local check. `examples/embed.html` shows every outcome. For WordPress, the plugin in
`wordpress/sourced-quotes/` wraps the same script in two shortcodes.

## What is not here

Judges, ingest, review sheets, the HTTP server and the say-aloud mirror are in the Python library only.
The wording of a `near` quote's `diff` differs between the two libraries, so a near quote cut in one has a
different id from the same quote cut in the other. Exact and same-words quotes get the same id in both.

## Tests

```
node --test "js/test/*.test.ts"            # the library, the shared rule cases, the built files
node js/build.mjs --check                  # dist/, the playground and the plugin match the sources
node js/test/browser/playground.e2e.mjs    # the playground in a real browser (needs Playwright)
node js/test/browser/embed.e2e.mjs         # the page script in a real browser (needs Playwright)
pytest tests                               # Python, plus records moved to JavaScript and back
```

`tests/record_rule_cases.json` is the list of rules both libraries are held to.

For an optional WordPress smoke test, run this from the repository root. The CLI downloads a disposable
WordPress installation. It activates the plugin, checks both shortcodes with an Arabic passage and ID,
and verifies that the script loads for a marked post and stays off an ordinary post. Run the browser
test above separately to check the badges and remote source handling.

```sh
npx --yes --package=@wp-playground/cli@3.1.71 wp-playground-cli run-blueprint \
  --wp=7.2 --php=8.3 --blueprint="$PWD/tests/wordpress-playground.json" \
  --mount="$PWD/wordpress/sourced-quotes:/wordpress/wp-content/plugins/sourced-quotes"
```
