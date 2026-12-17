<?php
/**
 * Plugin Name:       Sourced Quotes
 * Plugin URI:        https://github.com/bilalghalib/sourced-core
 * Description:       Checks each quote on a page against the source it names, in the reader's browser, and says whether the words are really there.
 * Version:           0.5.0
 * Requires at least: 6.3
 * Requires PHP:      7.4
 * Author:            Bilal Ghalib
 * Author URI:        https://bilalghalib.com
 * License:           MIT
 * License URI:       https://opensource.org/licenses/MIT
 * Text Domain:       sourced-quotes
 *
 * Two shortcodes, and one script that does the checking:
 *
 *   [sourced_source id="interview"] the full text the quotes are taken from [/sourced_source]
 *   [sourced_quote source="#interview"] the words being quoted [/sourced_quote]
 *
 * `source` is `#id` for a source on the same page, or the web address of a page or text file.
 * Nothing is saved on the server and nothing is sent anywhere by this plugin. When a source is another
 * address, the reader's browser fetches that address to read it.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const SOURCED_QUOTES_VERSION = '0.5.0';

/**
 * A `source` value that is safe to print: `#id`, or an http(s) address. Anything else is dropped.
 */
function sourced_quotes_clean_source( $source ) {
	$source = trim( (string) $source );
	if ( '' === $source ) {
		return '';
	}
	if ( '#' === $source[0] ) {
		$id = preg_replace( '/[^\p{L}\p{N}_\-:.]/u', '', substr( $source, 1 ) );
		return '' === $id ? '' : '#' . $id;
	}
	return esc_url_raw( $source, array( 'http', 'https' ) );
}

/**
 * [sourced_quote source="#interview"]words[/sourced_quote]
 */
function sourced_quotes_quote_shortcode( $atts, $content = '' ) {
	$atts   = shortcode_atts( array( 'source' => '' ), $atts, 'sourced_quote' );
	$source = sourced_quotes_clean_source( $atts['source'] );
	$words  = wp_kses_post( do_shortcode( (string) $content ) );
	if ( '' === $source ) {
		// With no source there is nothing to check against, so it is an ordinary quote.
		return '<blockquote class="sourced-quote">' . $words . '</blockquote>';
	}
	wp_enqueue_script( 'sourced-embed' );
	return '<blockquote class="sourced-quote" data-sourced-source="' . esc_attr( $source ) . '">' . $words . '</blockquote>';
}

/**
 * [sourced_source id="interview"]the full text[/sourced_source]
 */
function sourced_quotes_source_shortcode( $atts, $content = '' ) {
	$atts = shortcode_atts( array( 'id' => '' ), $atts, 'sourced_source' );
	$id   = substr( sourced_quotes_clean_source( '#' . $atts['id'] ), 1 );
	$text = wp_kses_post( do_shortcode( (string) $content ) );
	if ( '' === $id ) {
		return '<div class="sourced-source">' . $text . '</div>';
	}
	return '<div class="sourced-source" id="' . esc_attr( $id ) . '">' . $text . '</div>';
}

/**
 * The checking script is registered once and only loaded on pages that hold a sourced quote.
 */
function sourced_quotes_register_script() {
	wp_register_script(
		'sourced-embed',
		plugins_url( 'sourced-embed.js', __FILE__ ),
		array(),
		SOURCED_QUOTES_VERSION,
		array(
			'in_footer' => true,
			'strategy'  => 'defer',
		)
	);
}

/**
 * Quotes written by hand in a Custom HTML block carry `data-sourced-source` with no shortcode, so look for those too.
 */
function sourced_quotes_enqueue_for_marked_content( $content ) {
	if ( false !== strpos( (string) $content, 'data-sourced-source' ) ) {
		wp_enqueue_script( 'sourced-embed' );
	}
	return $content;
}

add_action( 'wp_enqueue_scripts', 'sourced_quotes_register_script' );
add_shortcode( 'sourced_quote', 'sourced_quotes_quote_shortcode' );
add_shortcode( 'sourced_source', 'sourced_quotes_source_shortcode' );
add_filter( 'the_content', 'sourced_quotes_enqueue_for_marked_content', 20 );
