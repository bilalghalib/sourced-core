<?php
// Runs the plugin's shortcodes with WordPress's functions replaced by small stand-ins, so the output can be
// checked without a WordPress install. Run by tests/test_wordpress_plugin.py:  php tests/wordpress_plugin_check.php
define( 'ABSPATH', '/' );
$enqueued = array();
$registered = array();
function add_action( $hook, $fn ) { $GLOBALS['actions'][ $hook ] = $fn; }
function add_filter( $hook, $fn, $priority = 10 ) { $GLOBALS['filters'][ $hook ] = $fn; }
function add_shortcode( $tag, $fn ) { $GLOBALS['shortcodes'][ $tag ] = $fn; }
function shortcode_atts( $defaults, $atts ) { return array_merge( $defaults, array_intersect_key( (array) $atts, $defaults ) ); }
function do_shortcode( $content ) { return $content; }
function wp_kses_post( $html ) { return preg_replace( '#<script\b.*?(</script>|$)#is', '', preg_replace( '/\son\w+\s*=\s*("[^"]*"|\'[^\']*\'|\S+)/i', '', $html ) ); }
function esc_attr( $text ) { return htmlspecialchars( $text, ENT_QUOTES, 'UTF-8' ); }
function esc_url_raw( $url, $protocols ) { return preg_match( '#^(' . implode( '|', $protocols ) . ')://[^\s"\'<>]+$#i', $url ) ? $url : ''; }
function plugins_url( $file, $plugin ) { return 'https://example.test/wp-content/plugins/sourced-quotes/' . $file; }
function wp_register_script( $handle, $src, $deps, $ver, $args ) { $GLOBALS['registered'][ $handle ] = compact( 'src', 'ver', 'args' ); }
function wp_enqueue_script( $handle ) { $GLOBALS['enqueued'][ $handle ] = true; }

require __DIR__ . '/../wordpress/sourced-quotes/sourced-quotes.php';

function check( $ok, $what ) { if ( ! $ok ) { fwrite( STDERR, "FAILED: $what\n" ); exit( 1 ); } }
$quote  = $GLOBALS['shortcodes']['sourced_quote'];
$source = $GLOBALS['shortcodes']['sourced_source'];

check( $quote( array( 'source' => '#interview' ), 'I can meet Friday.' ) === '<blockquote class="sourced-quote" data-sourced-source="#interview">I can meet Friday.</blockquote>', 'a quote with an #id source' );
check( isset( $GLOBALS['enqueued']['sourced-embed'] ), 'the script is asked for when a quote names a source' );
check( $quote( array( 'source' => 'https://example.test/talk.html' ), 'x' ) === '<blockquote class="sourced-quote" data-sourced-source="https://example.test/talk.html">x</blockquote>', 'a web address source' );
check( $quote( array( 'source' => 'javascript:alert(1)' ), 'x' ) === '<blockquote class="sourced-quote">x</blockquote>', 'a javascript: source is dropped' );
check( $quote( array( 'source' => '#a" onmouseover="alert(1)' ), 'x' ) === '<blockquote class="sourced-quote" data-sourced-source="#aonmouseoveralert1">x</blockquote>', 'an #id cannot break out of its attribute' );
check( $quote( array(), 'x' ) === '<blockquote class="sourced-quote">x</blockquote>', 'no source gives an ordinary quote' );
check( strpos( $quote( array( 'source' => '#s' ), 'words <script>alert(1)</script>' ), '<script' ) === false, 'scripts in the words are removed' );
check( $quote( array( 'source' => '#مصدر' ), 'قال المعلم' ) === '<blockquote class="sourced-quote" data-sourced-source="#مصدر">قال المعلم</blockquote>', 'an Arabic id and Arabic words' );
check( $source( array( 'id' => 'interview' ), '<p>Full text.</p>' ) === '<div class="sourced-source" id="interview"><p>Full text.</p></div>', 'a source block' );
check( $source( array( 'id' => '"><img src=x>' ), 't' ) === '<div class="sourced-source" id="imgsrcx">t</div>', 'a source id cannot carry markup' );
check( $source( array(), 't' ) === '<div class="sourced-source">t</div>', 'a source with no id' );

$GLOBALS['enqueued'] = array();
$filter = $GLOBALS['filters']['the_content'];
check( $filter( '<p>plain post</p>' ) === '<p>plain post</p>' && empty( $GLOBALS['enqueued'] ), 'a post with no sourced quote does not load the script' );
$filter( '<blockquote data-sourced-source="#s">x</blockquote>' );
check( isset( $GLOBALS['enqueued']['sourced-embed'] ), 'a hand-written quote loads the script' );

$GLOBALS['actions']['wp_enqueue_scripts']();
$reg = $GLOBALS['registered']['sourced-embed'];
check( $reg['src'] === 'https://example.test/wp-content/plugins/sourced-quotes/sourced-embed.js' && $reg['args']['strategy'] === 'defer', 'the script is registered from the plugin folder, deferred' );
check( file_exists( __DIR__ . '/../wordpress/sourced-quotes/sourced-embed.js' ), 'the script file ships with the plugin' );
echo "wordpress plugin: all checks passed\n";
