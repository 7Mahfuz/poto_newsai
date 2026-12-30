<?php
/**
 * Receives stories from NewsAI and saves each one as a draft.
 *
 * GET  /wp-json/potomac24-ai/v1/status   is the key right?
 * POST /wp-json/potomac24-ai/v1/drafts   one story, with its pictures
 *
 * Every request needs the key from Settings > NewsAI connection. The key can add drafts and their pictures, nothing
 * else: it can't publish, change or delete a post. A story that is already here is never overwritten.
 */

if ( ! defined( 'ABSPATH' ) ) {
	exit;
}

const P24_AI_KEY_HASH      = 'p24_ai_key_hash';
const P24_AI_AUTHOR        = 'p24_ai_author';
const P24_AI_MAX_PICTURES  = 20;
const P24_AI_PICTURE_BYTES = 8388608; // 8 MB

add_action( 'rest_api_init', function () {
	register_rest_route( 'potomac24-ai/v1', '/status', array(
		'methods'             => 'GET',
		'permission_callback' => 'p24_ai_allowed',
		'callback'            => function () {
			return array( 'ok' => true );
		},
	) );
	register_rest_route( 'potomac24-ai/v1', '/drafts', array(
		'methods'             => 'POST',
		'permission_callback' => 'p24_ai_allowed',
		'callback'            => 'p24_ai_receive',
	) );
} );

/** Only the saved key opens the two addresses above. WordPress keeps its hash, not the key. */
function p24_ai_allowed( WP_REST_Request $request ) {
	$hash = (string) get_option( P24_AI_KEY_HASH, '' );
	if ( '' === $hash ) {
		return new WP_Error( 'p24_ai_no_key', 'No key has been made in WordPress yet.', array( 'status' => 403 ) );
	}
	$key = (string) $request->get_header( 'X-NewsAI-Key' );
	if ( '' === $key || ! hash_equals( $hash, hash( 'sha256', $key ) ) ) {
		return new WP_Error( 'p24_ai_wrong_key', 'The key is not right.', array( 'status' => 401 ) );
	}
	return true;
}

/** The post made from this story earlier, or 0. One in the Trash doesn't count: the story can be sent again. */
function p24_ai_find( $newsai_id ) {
	$found = get_posts( array(
		'post_type'        => 'post',
		'post_status'      => array( 'draft', 'pending', 'future', 'publish', 'private' ),
		'meta_key'         => P24_AI_META,
		'meta_value'       => (string) $newsai_id,
		'fields'           => 'ids',
		'numberposts'      => 1,
		'suppress_filters' => true,
	) );
	return $found ? (int) $found[0] : 0;
}

function p24_ai_answer( $post_id, $created, $warnings = array() ) {
	return new WP_REST_Response( array(
		'post_id'  => $post_id,
		'created'  => $created,
		'status'   => get_post_status( $post_id ),
		'edit_url' => admin_url( 'post.php?post=' . $post_id . '&action=edit' ),
		'warnings' => $warnings,
	), $created ? 201 : 200 );
}

function p24_ai_receive( WP_REST_Request $request ) {
	$in = $request->get_json_params();
	$id = isset( $in['newsai_id'] ) ? absint( $in['newsai_id'] ) : 0;
	if ( ! $id || empty( $in['title'] ) || ! is_string( $in['title'] ) || empty( $in['content'] ) || ! is_string( $in['content'] ) ) {
		return new WP_Error( 'p24_ai_bad', 'The story needs a number, a headline and a text.', array( 'status' => 400 ) );
	}
	// Two quick presses must not make two posts. A lock left by a crash is ignored after five minutes.
	$lock = 'p24_ai_lock_' . $id;
	if ( ! add_option( $lock, time(), '', false ) ) {
		if ( time() - (int) get_option( $lock ) < 300 ) {
			return new WP_Error( 'p24_ai_busy', 'This story is being saved right now. Try again in a moment.', array( 'status' => 409 ) );
		}
		update_option( $lock, time(), false );
	}
	try {
		$existing = p24_ai_find( $id );
		return $existing ? p24_ai_answer( $existing, false ) : p24_ai_create( $id, $in );
	} finally {
		delete_option( $lock );
	}
}

function p24_ai_create( $id, $in ) {
	$warnings = array();
	$made     = array();

	// Pictures: [{data (base64), alt, caption, main}], in the order the text names them.
	$content = wp_kses_post( $in['content'] );
	$main    = 0;
	$list    = isset( $in['pictures'] ) && is_array( $in['pictures'] ) ? array_slice( array_values( $in['pictures'] ), 0, P24_AI_MAX_PICTURES ) : array();
	foreach ( $list as $i => $picture ) {
		$attachment = is_array( $picture ) ? p24_ai_save_picture( $id, $i, $picture ) : new WP_Error( 'p24_ai_picture', 'not a picture' );
		if ( is_wp_error( $attachment ) ) {
			$warnings[] = 'WordPress could not save a picture: ' . $attachment->get_error_message();
			continue;
		}
		$made[] = $attachment;
		if ( ! empty( $picture['main'] ) ) {
			$main = $attachment;
		}
		$content = str_replace( '[[p24-picture-' . $i . ']]', p24_ai_picture_block( $attachment ), $content );
	}
	$content = preg_replace( '/\[\[p24-picture-\d+\]\]\s*/', '', $content );

	$categories = array();
	foreach ( isset( $in['categories'] ) ? (array) $in['categories'] : array() as $name ) {
		$name = sanitize_text_field( (string) $name );
		$term = get_term_by( 'name', $name, 'category' );
		if ( ! $term ) {
			$term = get_term_by( 'name', esc_html( $name ), 'category' ); // "Tech & AI" is kept as "Tech &amp; AI"
		}
		if ( $term ) {
			$categories[] = (int) $term->term_id;
		} else {
			$warnings[] = 'WordPress has no category "' . $name . '".';
		}
	}

	$post_id = wp_insert_post( wp_slash( array(
		'post_type'     => 'post',
		'post_status'   => 'draft',
		'post_title'    => sanitize_text_field( $in['title'] ),
		'post_content'  => $content,
		'post_excerpt'  => isset( $in['excerpt'] ) ? sanitize_textarea_field( (string) $in['excerpt'] ) : '',
		'post_author'   => p24_ai_author(),
		'post_category' => $categories,
		'tags_input'    => array_map( 'sanitize_text_field', array_map( 'strval', isset( $in['tags'] ) ? array_slice( (array) $in['tags'], 0, 20 ) : array() ) ),
		'meta_input'    => array( P24_AI_META => (string) $id ),
	) ), true );
	if ( is_wp_error( $post_id ) ) {
		foreach ( $made as $attachment ) {
			wp_delete_attachment( $attachment, true );
		}
		return new WP_Error( 'p24_ai_save', 'WordPress could not save the draft: ' . $post_id->get_error_message(), array( 'status' => 500 ) );
	}
	foreach ( $made as $attachment ) {
		wp_update_post( array( 'ID' => $attachment, 'post_parent' => $post_id ) );
	}
	if ( $main ) {
		set_post_thumbnail( $post_id, $main );
	}
	return p24_ai_answer( $post_id, true, $warnings );
}

/** The media library number of a picture, or WP_Error. */
function p24_ai_save_picture( $id, $i, $picture ) {
	$data = isset( $picture['data'] ) && is_string( $picture['data'] ) ? base64_decode( $picture['data'], true ) : false;
	if ( ! $data || strlen( $data ) > P24_AI_PICTURE_BYTES ) {
		return new WP_Error( 'p24_ai_picture', 'it is empty or too large.' );
	}
	$info  = @getimagesizefromstring( $data );
	$types = array( 'image/jpeg' => 'jpg', 'image/png' => 'png', 'image/webp' => 'webp' );
	if ( ! $info || ! isset( $types[ $info['mime'] ] ) ) {
		return new WP_Error( 'p24_ai_picture', 'it is not a JPEG, PNG or WebP picture.' );
	}
	require_once ABSPATH . 'wp-admin/includes/image.php';
	$file = wp_upload_bits( 'newsai-' . $id . '-' . ( $i + 1 ) . '.' . $types[ $info['mime'] ], null, $data );
	if ( ! empty( $file['error'] ) ) {
		return new WP_Error( 'p24_ai_picture', (string) $file['error'] );
	}
	$alt        = sanitize_text_field( isset( $picture['alt'] ) ? (string) $picture['alt'] : '' );
	$attachment = wp_insert_attachment( wp_slash( array(
		'post_mime_type' => $info['mime'],
		'post_title'     => $alt ? $alt : 'NewsAI picture',
		'post_excerpt'   => sanitize_text_field( isset( $picture['caption'] ) ? (string) $picture['caption'] : '' ),
		'post_status'    => 'inherit',
		'post_author'    => p24_ai_author(),
	) ), $file['file'], 0, true );
	if ( is_wp_error( $attachment ) ) {
		wp_delete_file( $file['file'] );
		return $attachment;
	}
	wp_update_attachment_metadata( $attachment, wp_generate_attachment_metadata( $attachment, $file['file'] ) );
	update_post_meta( $attachment, '_wp_attachment_image_alt', wp_slash( $alt ) );
	return $attachment;
}

function p24_ai_picture_block( $attachment ) {
	$caption = wp_get_attachment_caption( $attachment );
	return sprintf(
		'<!-- wp:image {"id":%1$d,"sizeSlug":"large","linkDestination":"none"} --><figure class="wp-block-image size-large"><img src="%2$s" alt="%3$s" class="wp-image-%1$d"/>%4$s</figure><!-- /wp:image -->',
		$attachment,
		esc_url( wp_get_attachment_image_url( $attachment, 'large' ) ),
		esc_attr( get_post_meta( $attachment, '_wp_attachment_image_alt', true ) ),
		$caption ? '<figcaption class="wp-element-caption">' . esc_html( $caption ) . '</figcaption>' : ''
	);
}

/** Who the drafts are filed under. */
function p24_ai_author() {
	return (int) get_option( P24_AI_AUTHOR, 0 );
}

/* Settings > NewsAI connection: make the key, choose the author. Administrators only. */

add_action( 'admin_menu', function () {
	add_options_page( 'NewsAI connection', 'NewsAI connection', 'manage_options', 'p24-ai', 'p24_ai_settings_page' );
} );

function p24_ai_settings_page() {
	if ( ! current_user_can( 'manage_options' ) ) {
		return;
	}
	$new_key = '';
	if ( isset( $_POST['p24_ai_do'] ) ) {
		check_admin_referer( 'p24_ai' );
		$do = sanitize_key( $_POST['p24_ai_do'] );
		if ( 'author' === $do ) {
			update_option( P24_AI_AUTHOR, absint( $_POST['p24_ai_author'] ?? 0 ), false );
			echo '<div class="notice notice-success"><p>Author saved.</p></div>';
		} elseif ( 'key' === $do ) {
			$new_key = wp_generate_password( 48, false );
			update_option( P24_AI_KEY_HASH, hash( 'sha256', $new_key ), false );
			if ( ! p24_ai_author() ) {
				update_option( P24_AI_AUTHOR, p24_ai_first_author(), false );
			}
		} elseif ( 'off' === $do ) {
			delete_option( P24_AI_KEY_HASH );
			echo '<div class="notice notice-success"><p>Disconnected. NewsAI can no longer send stories.</p></div>';
		}
	}
	$connected = (bool) get_option( P24_AI_KEY_HASH );
	?>
	<div class="wrap">
		<h1>NewsAI connection</h1>
		<p>NewsAI sends approved stories here as drafts. Find them under <a href="<?php echo esc_url( admin_url( P24_AI_PAGE ) ); ?>">Posts &gt; News AI Post</a>. Nothing is published until somebody here presses Publish.</p>
		<?php if ( $new_key ) : ?>
			<div class="notice notice-warning inline">
				<p><strong>Copy this key now. It is shown only once.</strong></p>
				<p><input type="text" readonly class="large-text code" value="<?php echo esc_attr( $new_key ); ?>" onfocus="this.select()" aria-label="The new key"></p>
				<p>On the NewsAI server (Render &gt; Environment), save it as <code>WORDPRESS_AI_KEY</code>. Don't send it by email or chat.</p>
			</div>
		<?php endif; ?>
		<h2>Key</h2>
		<p><?php echo $connected ? 'A key is set. Making a new one stops the old one.' : 'No key yet: NewsAI can\'t send stories.'; ?></p>
		<form method="post" style="display:inline-block">
			<?php wp_nonce_field( 'p24_ai' ); ?>
			<input type="hidden" name="p24_ai_do" value="key">
			<?php submit_button( $connected ? 'Make a new key' : 'Make a key', 'primary', 'submit', false, $connected ? array( 'onclick' => "return confirm('The old key stops working at once. Make a new one?')" ) : array() ); ?>
		</form>
		<?php if ( $connected ) : ?>
			<form method="post" style="display:inline-block">
				<?php wp_nonce_field( 'p24_ai' ); ?>
				<input type="hidden" name="p24_ai_do" value="off">
				<?php submit_button( 'Disconnect', 'secondary', 'submit', false ); ?>
			</form>
		<?php endif; ?>
		<h2>Author</h2>
		<form method="post">
			<?php wp_nonce_field( 'p24_ai' ); ?>
			<input type="hidden" name="p24_ai_do" value="author">
			<p>
				<label for="p24_ai_author">Drafts from NewsAI are filed under</label>
				<?php
				wp_dropdown_users( array(
					'name'       => 'p24_ai_author',
					'id'         => 'p24_ai_author',
					'selected'   => p24_ai_author() ? p24_ai_author() : p24_ai_first_author(),
					'capability' => array( 'edit_posts' ),
				) );
				submit_button( 'Save author', 'secondary', 'submit', false );
				?>
			</p>
		</form>
	</div>
	<?php
}

/** "Staff Correspondent", the site's usual byline, or else whoever is signed in. */
function p24_ai_first_author() {
	foreach ( get_users( array( 'capability' => array( 'edit_posts' ) ) ) as $user ) {
		if ( 'Staff Correspondent' === $user->display_name ) {
			return (int) $user->ID;
		}
	}
	return get_current_user_id();
}
