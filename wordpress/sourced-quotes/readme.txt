=== Sourced Quotes ===
Contributors: bilalghalib
Tags: quotes, citations, sources, fact checking
Requires at least: 6.3
Tested up to: 6.3
Requires PHP: 7.4
Stable tag: 0.5.0
License: MIT
License URI: https://opensource.org/licenses/MIT

Checks each quote on a page against the source it names and says whether the words are really there.

== Description ==

Put the full text of a source on the page, or point at its address, and mark your quotes. When someone reads
the page, their browser checks each quote against its source and adds one line under it:

* Exact words from the source
* Same words as the source (only capitals, punctuation or Arabic vowel marks differ)
* Close, but the source says: followed by what the source really says
* These words were not found in the source

Two shortcodes:

`[sourced_source id="interview"] the full text [/sourced_source]`

`[sourced_quote source="#interview"] the words you are quoting [/sourced_quote]`

`source` can also be the web address of a page or a text file. A source on another website has to allow
being read from yours, or the line says the source could not be read.

The plugin saves nothing and sends nothing. The check is the open source Sourced quote check, the same one
the sourced-core library uses: https://github.com/bilalghalib/sourced-core

== Installation ==

1. Copy the `sourced-quotes` folder into `wp-content/plugins/`.
2. Turn on "Sourced Quotes" on the Plugins screen.
3. Use the two shortcodes in a post or page.

== Changelog ==

= 0.5.0 =
First version.
