# The hosted board (not built here)

The JavaScript library and the playground show two people saying yes to each other by passing links. What they
do not do is help someone find the right person to offer to. That needs a place both can reach: a board.

This note says what such a board would be, so that it is built once, in the right place.

## What it holds

- A public address for an offer: the topic, the offering person's handle, and the sealed fingerprint from
  `makeOffer`. None of the words.
- Embeddings that people choose to publish, so that topics can be matched by meaning and not only by a label.
  An embedding is made on the person's own device. The readable text never goes to the board.
- Asks and releases passing through, if the two people want the board to carry them. A release should be
  sealed for the asking person before it leaves the device; the playground's plain links do not do that.

## What it never holds

- Source text, quotes or claim wording in a form the board can read.
- A person's whole record. That stays in their browser or their own SQLite file.

## Where it belongs

This is the Common Ground design (the finding engine: device embeds locally, publishes only flags near public
anchors, the server pairs handles, and contact opens only when both say yes). Its privacy review already found
the hard parts: a board that can question devices, many handles for one person, and small groups where a topic
alone identifies someone. The board should be built there, on that review, and use this library for the two
things it already does: the quote check, and the offer, ask and release messages in `js/src/sourced-exchange.ts`.

Anyone could host a board, since it holds nothing readable. Whether embeddings are safe to publish as they are
is an open question for that work: text can sometimes be partly recovered from an embedding, so "it is only
numbers" is not by itself a reason to call it public.
