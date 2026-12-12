from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: CI passes unset variables as "" (e.g. `${{ vars.MAX_ITEMS_PER_SOURCE }}`); treat
    # those as "not set" so the default applies instead of failing to parse.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", env_ignore_empty=True)

    # Database (local docker Postgres, or a Supabase/Neon connection string)
    database_url: str = "postgresql+psycopg://newsai:newsai@localhost:5432/newsai"

    # Admin login (prototype: one admin account from env)
    admin_email: str = "admin@newsai.local"
    admin_password: str = "change-me"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_hours: int = 24 * 7
    cors_origins: str = "http://localhost:5173"
    # Shared secret for an external cron (e.g. cron-job.org) calling /api/pipeline/trigger
    pipeline_trigger_token: str = ""

    # Our own OpenAI-style Gemini web API, the last resort for every task (often slow). Base URL ends in /v1.
    gemini_web_url: str = ""
    gemini_web_key: str = ""
    gemini_web_model: str = "gemini"
    gemini_web_rpm: int = 10
    gemini_web_timeout: float = 180.0

    # LLM providers. One key, or several comma-separated keys that are rotated:
    #   GEMINI_API_KEYS=key1,key2   GROQ_API_KEYS=key1,key2
    # (The singular GEMINI_API_KEY / GROQ_API_KEY also work and are merged in.)
    gemini_api_key: str = ""
    groq_api_key: str = ""
    gemini_api_keys: str = ""
    groq_api_keys: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-001"
    groq_model_fast: str = "openai/gpt-oss-20b"
    groq_model_smart: str = "openai/gpt-oss-120b"
    # Speech to text on the Record & transcribe page (Groq-hosted Whisper; Gemini is the fallback).
    groq_whisper_model: str = "whisper-large-v3-turbo"
    embedding_dim: int = 768
    # Free-tier pacing (requests per minute)
    gemini_rpm: int = 10
    # A Gemini call that hasn't answered by then is dropped and the router moves on to the next provider. A long
    # story can take over 3 minutes; without a limit one hung request stalled the hourly run for half an hour.
    gemini_timeout: float = 240.0
    groq_rpm: int = 30

    # Images (optional free APIs)
    pexels_api_key: str = ""
    unsplash_access_key: str = ""
    # AI image remake in Review ("make it a night scene", "remove the logo"): Cloudflare Workers AI, free plan
    # (10,000 neurons a day per account, roughly 80 edits with FLUX.2 [klein] 4B). Token needs Workers AI
    # Read + Edit. One account in CLOUDFLARE_ACCOUNT_ID/_API_TOKEN, and/or several in CLOUDFLARE_ACCOUNTS as
    # comma-separated account_id:token pairs. When a token is refused (expired) or an account's daily limit
    # is used up, the next account takes over.
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    cloudflare_accounts: str = ""
    image_edit_model: str = "@cf/black-forest-labs/flux-2-klein-4b"
    # A new picture from a text description (the daily desk's AI image, and "Generate" in Review), same accounts.
    # FLUX.1 [schnell] costs about 50 neurons per 1024x576 picture, so ~190 a day on one free account.
    image_gen_model: str = "@cf/black-forest-labs/flux-1-schnell"
    # Social posts on the Review queue ("Get social posts"): today's LinkedIn and Facebook posts from the
    # Potomac24 list, read through Apify store actors (free plan: $5 of usage a month). Token: Apify Console >
    # Settings > API & Integrations. Several tokens may be given, comma-separated: a run uses the one with the most
    # credit left and moves on when one is refused or out of credit. Each run asks only for today's posts (Eastern time); maxTotalChargeUsd
    # caps what one run may cost.
    apify_token: str = ""
    apify_linkedin_actor: str = "harvestapi~linkedin-company-posts"
    apify_facebook_actor: str = "apify~facebook-posts-scraper"
    apify_max_posts_per_page: int = 10
    apify_max_charge_usd: float = 0.5
    # YouTube Data API v3 key (free quota): lets "youtube" sources read a channel's latest uploads.
    youtube_api_key: str = ""
    # Newsletter inbox (optional): a mailbox subscribed to organizations' newsletters and press lists.
    newsletter_imap_host: str = ""
    newsletter_imap_port: int = 993
    newsletter_imap_user: str = ""
    newsletter_imap_password: str = ""
    newsletter_imap_folder: str = "INBOX"
    # Operator contact (website or email) sent in the API User-Agent. Wikimedia Commons requires it
    # (https://w.wiki/4wJS), so Wikimedia image search is enabled only when this is set.
    bot_contact: str = ""
    # Public base URL of this API (e.g. https://newsai-api.onrender.com), used to build links to uploaded
    # photos. When empty it is taken from the request (X-Forwarded-Proto / Host).
    public_api_url: str = ""
    # Editorial workspace: how much material (characters) the AI reads per chat answer. Gemini takes far more,
    # but staying near 300k characters (~75k tokens) keeps free-tier answers quick and inside token limits.
    workspace_context_chars: int = 300_000
    # Recordings inbox. ffmpeg cuts long recordings into parts on the server (installed in the Dockerfile);
    # leave empty to find it on PATH. Without it, only recordings up to 19 MB can arrive through the inbox.
    ffmpeg_path: str = ""
    # Google Drive folder the team (or Zapier) saves recordings into. Share the folder with the service
    # account's email; paste the service account key JSON (or a path to it) here.
    drive_inbox_folder_id: str = ""
    drive_service_account_json: str = ""
    # Mailbox folder recordings are emailed into. Host, user and password default to NEWSLETTER_IMAP_*.
    recordings_imap_host: str = ""
    recordings_imap_port: int = 993
    recordings_imap_user: str = ""
    recordings_imap_password: str = ""
    recordings_imap_folder: str = ""

    # Scoop Radar checks SEC Form D filings and federal SBIR/STTR awards every 3 hours while the API is awake.
    radar_auto_check: bool = True

    # The hourly news run (Potomac24 list scan + drafts, and the free sources when switched on) also runs inside the
    # API while it's awake. It skips an hour when another run (GitHub Action, "Run now") already started in it.
    # Never uses Apify: social posts are only fetched from the UI.
    pipeline_auto_run: bool = True
    pipeline_auto_run_minutes: int = 60

    # The server calls its own public /api/health every KEEP_AWAKE_MINUTES so free Render doesn't put it to sleep.
    # On Render the address comes from RENDER_EXTERNAL_URL; elsewhere it's off unless KEEP_AWAKE_URL is set.
    keep_awake: bool = True
    keep_awake_minutes: int = 10
    keep_awake_url: str = ""

    # Magazine setup reads published stories from this WordPress REST API (the one the Potomac24 app uses).
    # Point it at a mirror of the API if the site's firewall ever blocks this server.
    magazine_wp_base: str = "https://potomac24.com/wp-json/wp/v2"

    # "Run now" via GitHub Actions (optional; otherwise runs inside the API process)
    github_token: str = ""
    github_repo: str = ""  # owner/repo
    github_workflow: str = "pipeline.yml"
    github_ref: str = "main"

    # Pipeline tuning
    # Honest bot UA. We never impersonate a browser: sites that block bots should be added via their RSS feed.
    http_user_agent: str = "Mozilla/5.0 (compatible; NewsAI-Prototype/0.1; news aggregation research)"
    robots_agent: str = "NewsAI"  # token matched against robots.txt User-agent lines
    # Fetching feed/article URLs on private networks (localhost, 10.x, 169.254.x) is refused unless this is
    # set; only enable it for local testing against feeds you serve yourself.
    allow_private_fetch: bool = False
    # Minute past the hour the GitHub Actions cron fires (pipeline.yml "5 * * * *"); shown on the dashboard.
    pipeline_cron_minute: int = 5
    # Refuse to start with the placeholder admin password / JWT secret when this is "production".
    # Render sets RENDER=true, which counts as production too.
    app_env: str = "development"
    max_items_per_source: int = 15
    max_clusters_per_run: int = 5
    cluster_similarity: float = 0.80
    cluster_window_hours: int = 48
    single_source_after_hours: int = 6
    originality_max_overlap: float = 0.12  # max share of 5-grams copied from any one source
    # Daily desk (hourly run over the Potomac24 list): drafts written per run, and how recent an item must be
    # (by its publish date) to be written automatically. Older or undated items wait for an editor.
    desk_max_drafts_per_run: int = 6
    desk_lookback_hours: int = 36
    desk_web_search: bool = True  # a post with no readable link: look its headline up on Bing News
    # General News (regional news websites in DC, MD, VA, PA): the same hourly run, after the Potomac24 list.
    # Capped, because the free AI is shared: Potomac24 drafts go first and general news never crowds them out.
    general_news_enabled: bool = True
    general_max_drafts_per_run: int = 10
    general_lookback_hours: int = 12  # only news this recent is written automatically; the rest waits listed

    @property
    def is_production(self) -> bool:
        import os

        return self.app_env.lower() in ("production", "prod") or os.environ.get("RENDER", "").lower() == "true"

    @property
    def gemini_keys(self) -> list[str]:
        return _split_keys(self.gemini_api_key, self.gemini_api_keys)

    @property
    def groq_keys(self) -> list[str]:
        return _split_keys(self.groq_api_key, self.groq_api_keys)

    @property
    def apify_tokens(self) -> list[str]:
        return _split_keys(self.apify_token)

    @property
    def cloudflare_pairs(self) -> list[tuple[str, str]]:
        """(account id, API token) for each Cloudflare account, the single pair first.

        Id and token may be joined by ":", ".", "|", "/", "=" or a space: some hosts' env-var forms refuse
        ":". "." is safe because account ids are hex and tokens use only letters, digits, "_" and "-".
        """
        import re

        single = f"{self.cloudflare_account_id.strip()}:{self.cloudflare_api_token.strip()}"
        pairs = []
        for entry in _split_keys(single if single != ":" else "", self.cloudflare_accounts):
            parts = re.split(r"\s*[:.|/=]\s*|\s+", entry.strip(), maxsplit=1)
            account, token = (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ("", "")
            if account and token and (account, token) not in pairs:
                pairs.append((account, token))
        return pairs


def _split_keys(*values: str) -> list[str]:
    """Merge single + comma/newline-separated keys, dropping blanks and duplicates (order kept)."""
    keys: list[str] = []
    for value in values:
        for k in value.replace("\n", ",").split(","):
            k = k.strip().strip('"').strip("'")
            if k and k not in keys:
                keys.append(k)
    return keys


@lru_cache
def get_settings() -> Settings:
    return Settings()
