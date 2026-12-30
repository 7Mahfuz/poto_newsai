<?php
/**
 * Plugin Name: Potomac24 AI Posts
 * Description: Adds Posts > News AI Post: the stories that came from NewsAI, waiting to be checked and published.
 * Version: 0.2.1
 * Requires at least: 6.0
 * Requires PHP: 7.4
 * Author: Potomac24
 *
 * An AI post is a normal post that carries the P24_AI_META field, so the editor, theme and SEO tools work as usual.
 * This file adds the menu and its list; receive.php takes the stories in, as drafts only.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const P24_AI_META = '_newsai_id';
const P24_AI_PAGE = 'edit.php?p24_ai=1';

require_once __DIR__ . '/receive.php';

/** True on the News AI Post list. */
function p24_ai_is_list() {
	global $pagenow;
	return is_admin() && 'edit.php' === $pagenow && ! empty( $_GET['p24_ai'] )
		&& ( empty( $_GET['post_type'] ) || 'post' === $_GET['post_type'] );
}

/** The menu, right after All Posts. */
add_action( 'admin_menu', function () {
	add_submenu_page( 'edit.php', 'News AI Post', 'News AI Post', 'edit_posts', P24_AI_PAGE, '', 1 );
} );

add_filter( 'submenu_file', function ( $file ) {
	return p24_ai_is_list() ? P24_AI_PAGE : $file;
} );

/** Heading and empty text of the list. */
add_action( 'load-edit.php', function () {
	if ( ! p24_ai_is_list() ) {
		return;
	}
	$labels            = get_post_type_object( 'post' )->labels;
	$labels->name      = 'News AI Post';
	$labels->not_found = 'No News AI posts yet. Stories sent from NewsAI will appear here as drafts.';
} );

/** Only posts that came from NewsAI. */
add_action( 'pre_get_posts', function ( $query ) {
	if ( ! p24_ai_is_list() || ! $query->is_main_query() ) {
		return;
	}
	$ours     = array( 'key' => P24_AI_META, 'compare' => 'EXISTS' );
	$existing = $query->get( 'meta_query' );
	$query->set( 'meta_query', $existing ? array( 'relation' => 'AND', $existing, $ours ) : array( $ours ) );
} );

/** Keep the list on News AI Post when somebody searches or filters. */
add_action( 'restrict_manage_posts', function () {
	if ( p24_ai_is_list() ) {
		echo '<input type="hidden" name="p24_ai" value="1">';
	}
} );

/** All / Drafts / Published ... with the numbers of AI posts, not of the whole site. */
add_filter( 'views_edit-post', function ( $views ) {
	if ( ! p24_ai_is_list() ) {
		return $views;
	}
	global $wpdb;
	$rows = $wpdb->get_results( $wpdb->prepare(
		"SELECT p.post_status AS status, COUNT(DISTINCT p.ID) AS n FROM {$wpdb->posts} p
		 JOIN {$wpdb->postmeta} m ON m.post_id = p.ID AND m.meta_key = %s
		 WHERE p.post_type = 'post' GROUP BY p.post_status",
		P24_AI_META
	) );
	$counts = wp_list_pluck( $rows, 'n', 'status' );
	$now    = isset( $_GET['post_status'] ) ? sanitize_key( $_GET['post_status'] ) : '';
	$link   = function ( $status, $label, $n ) use ( $now ) {
		$url = admin_url( P24_AI_PAGE . ( $status ? '&post_status=' . $status : '' ) );
		return sprintf(
			'<a href="%s"%s>%s <span class="count">(%s)</span></a>',
			esc_url( $url ),
			$now === $status ? ' class="current" aria-current="page"' : '',
			esc_html( $label ),
			esc_html( number_format_i18n( $n ) )
		);
	};

	$all = 0;
	$out = array();
	foreach ( get_post_stati( array( 'show_in_admin_status_list' => true ), 'objects' ) as $status ) {
		$n = isset( $counts[ $status->name ] ) ? (int) $counts[ $status->name ] : 0;
		if ( $status->show_in_admin_all_list ) {
			$all += $n;
		}
		if ( $n ) {
			$out[ $status->name ] = $link( $status->name, $status->label, $n );
		}
	}
	return array( 'all' => $link( '', 'All', $all ) ) + $out;
} );
