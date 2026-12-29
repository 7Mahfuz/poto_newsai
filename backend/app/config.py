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
    # Emails through Resend: invites and "Forgot password" links. The sender's domain must be verified in Resend.
    resend_api_key: str = ""
    email_from: str = ""  # e.g. NewsAI <newsai@potomac24.com>
    app_url: str = ""  # the web app's address for links in emails; empty: the first of CORS_ORIGINS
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

    # Free fallbacks after Gemini and Groq, before our own Gemini web API (OpenAI-style gateways).
    # One key or several, comma-separated. Each tier lists models tried in order on the same key.
    # FreeModel (https://freemodel.in): 1M tokens a month and 30 requests a minute on the free plan.
    freemodel_api_key: str = ""
    freemodel_api_keys: str = ""
    freemodel_base_url: str = "https://freemodel.in/v1"
    # Free-plan models (2026-12-12): claude-haiku-5.5 (Anthropic), gpt-6.2-astra (OpenAI; uses plan tokens about
    # 4x faster on input and 20x on output), grok-4.7, glm-5.3-flash, deepseek-v4.1-flash-1017. Sonnet/Opus are paid.
    freemodel_models_fast: str = "deepseek-v4.1-flash-1017,glm-5.3-flash,claude-haiku-5.5"
    freemodel_models_smart: str = "claude-haiku-5.5,gpt-6.2-astra,deepseek-v4.1-flash-1017"
    freemodel_rpm: int = 30
    freemodel_timeout: float = 180.0
    # NaraRouter (https://router.bynara.id): only its "-free" models answer without credit; daily free allowance,
    # 50 requests a minute and 5 at a time on the first tier.
    bynara_api_key: str = ""
    bynara_api_keys: str = ""
    bynara_base_url: str = "https://router.bynara.id/v1"
    # Ordered for accuracy (owner: accuracy before speed). Tested 2026-12-12: muse-ember invented nothing, mistral-medium
    # added filler but no facts, glm-5.3-flash hung for 5 minutes before "service unavailable".
    bynara_models_fast: str = "muse-ember-1.1-free,mistral-medium-free,glm-5.3-flash-free"
    bynara_models_smart: str = "muse-ember-1.1-free,mistral-medium-free,glm-5.3-flash-free"
    bynara_rpm: int = 40
    bynara_timeout: float = 120.0
    # TokenHarbor (https://tokenharbor.ai): only ":free" models answer without balance; free allowance over a rolling
    # 7 days, 60 requests a minute. Ordered for accuracy (tested 2026-12-12): muse-ember invented nothing, deepseek
    # v4.1 flash invented nothing, deepseek v4 flash is accurate but slow (150 s). The mimo models invented details.
    tokenharbor_api_key: str = ""
    tokenharbor_api_keys: str = ""
    tokenharbor_base_url: str = "https://tokenharbor.ai/v1"
    tokenharbor_models_fast: str = "muse-ember-1.1:free,deepseek-v4.1-flash:free,deepseek-v4-flash:free"
    tokenharbor_models_smart: str = "muse-ember-1.1:free,deepseek-v4.1-flash:free,deepseek-v4-flash:free"
    tokenharbor_rpm: int = 50
    tokenharbor_timeout: float = 180.0
    # Claude (https://platform.claude.com, paid): web research, reading pictures, picture prompts. Empty: not used.
    anthropic_api_key: str = ""
    # The Claude model when none is chosen in Settings > Claude: claude-opus-5-5 | claude-sonnet-5-5 | claude-haiku-5-5
    claude_model: str = "claude-opus-5-5"
    # OpenRouter (https://openrouter.ai): 50 free-model requests a day per account, about 20 a minute.
    openrouter_api_key: str = ""
    openrouter_api_keys: str = ""
    openrouter_models_fast: str = "nvidia/nemotron-3.5-lightning:free,meta/muse-ember-1.1:free,openrouter/free"
    openrouter_models_smart: str = (
        "meta/muse-ember-1.1:free,nvidia/nemotron-3-ultra-550b-a55b:free,google/gemma-4-31b-it:free,openrouter/free"
    )
    openrouter_rpm: int = 20
    openrouter_timeout: float = 120.0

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
    # A new picture from a text description ("Generate" in Review; never made on its own since 2026-12-19: the
    # client found automatic AI pictures fake). FLUX.2 [dev], the best Workers AI model, costs about 3,000-3,750
    # neurons a wide picture, so ~3 a day per free account (10,000 neurons). FLUX.1 [schnell] (~50 neurons) is
    # cheap but looks cheap.
    image_gen_model: str = "@cf/black-forest-labs/flux-2-dev"
    # Every AI picture is drawn in this one house style: an illustration, never a fake photo of a real event.
    image_house_style: str = (
        "Modern editorial illustration in a clean flat style: simple geometric shapes, soft grain texture, a calm "
        "palette of deep charcoal, cobalt blue and small touches of red, generous empty space, "
        "professional and optimistic. Not a photograph. People, if any, are simplified figures without detailed faces"
    )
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

    # "Send to WordPress" on approved stories: the Potomac24 AI Posts plugin saves them as drafts (never published).
    # The key is made in WordPress under Settings > NewsAI connection. No key = the button is off.
    wordpress_ai_url: str = "https://potomac24.com/wp-json/potomac24-ai/v1"
    wordpress_ai_key: str = ""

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
    desk_web_search: bool = True  # a post with no readable link: look its headline up on the web (search providers below)
    # A website story, when its draft is first written: search the same story on the web (every search that is on,
    # Google through Apify included: about a minute and $0.0045 a draft), read the pages that tell the same story,
    # write from all of them and offer their photos. Off: written from its own page (and its posts) only.
    desk_coverage_search: bool = True
    # People a post names (LinkedIn mentions, profile links): their LinkedIn profiles are read through Apify
    # (HarvestAPI profile reader, no cookies, $0.004 a profile, no e-mail search; at most 3 a post) and the story says
    # who they are, like the client's editor did for TEDCO's intern post (2026-12-22). Off: profiles aren't read.
    desk_read_profiles: bool = True
    apify_profile_actor: str = "harvestapi~linkedin-profile-scraper"

    # Web search without AI: "Find this story on the web" (Review) and the social-post lookup above. Providers are
    # tried in WEB_SEARCH_PROVIDERS order; one that isn't switched on or has no key is skipped. Results are merged.
    web_search_providers: str = "apify_google,duckduckgo,bing_news,searxng,brave,tavily,exa,ddgs"
    web_search_max_results: int = 8  # per provider
    web_check_pages: int = 6  # result pages opened and compared with the story
    # DuckDuckGo's plain HTML page (html.duckduckgo.com: its robots.txt allows programs). Free, no key.
    duckduckgo_enabled: bool = True
    # Bing News RSS (bing.com/news/search?format=rss). Free, no key; results come with dates.
    bing_news_enabled: bool = True
    # ddgs (github.com/deedy5/ddgs, formerly duckduckgo_search): good news results with dates, but it presents itself
    # as a random web browser and calls DuckDuckGo addresses its robots.txt asks programs not to use. Off by default.
    ddgs_enabled: bool = False
    # Your own SearXNG server (docs/potomac24/SEARXNG_SETUP.md), e.g. https://searx.example.com. JSON format on.
    searxng_url: str = ""
    searxng_token: str = ""  # optional: sent as a Bearer token if your server sits behind one
    # Paid search APIs with small free credits (keys from their dashboards). Empty = not used.
    brave_api_key: str = ""  # https://api-dashboard.search.brave.com (News Search)
    tavily_api_key: str = ""  # https://app.tavily.com
    exa_api_key: str = ""  # https://dashboard.exa.ai
    # Google results through Apify's "Google Search Results Scraper" (same APIFY_TOKEN as social posts). On by
    # default (the owner's choice, 2026-12-21; it only runs when APIFY_TOKEN is set): each search costs about $0.0045
    # of the free plan's $5 a month (one page of about 10 results) and takes about a minute (Apify starts a run per
    # search). Scraping Google is against Google's terms; the owner accepted that. APIFY_GOOGLE_ENABLED=false turns it off.
    apify_google_enabled: bool = True
    apify_google_actor: str = "apify~google-search-scraper"
    apify_google_country: str = "us"
    # Pages and files (PDF reports) that refuse the app (a bot block like tedcomd.com's Cloudflare, or robots.txt) are
    # read through Apify's Website Content Crawler instead (owner's choice, 2026-12-21): plain downloads first (about a
    # minute, $0.004 for all of a post's blocked links), then a real browser from residential addresses for what is
    # still missing (about $0.015 a page). Every page the app reads falls back to it (owner, 2026-12-22: "we need read
    # all blocked pages"): story pages and their links, same-story search results, pages added to a draft, the
    # organizations' news and events listing pages the scans read, and the hourly run's article pages. Not feeds,
    # sitemaps or JSON: the crawler only returns web pages and documents. false = such pages are skipped.
    apify_reader_enabled: bool = True
    apify_reader_actor: str = "apify~website-content-crawler"
    apify_reader_proxy: str = "RESIDENTIAL"  # proxy group of the browser step; empty = Apify's ordinary addresses
    # Pages sent to Apify in any hour, all features together (0 = no limit): 40 pages cost at most about $0.60.
    apify_reader_pages_per_hour: int = 40
    # Of those, the blocked article pages one hourly run reads (the rest keep their feed summary).
    apify_reader_pipeline_pages: int = 10
    # General News (regional news websites in DC, MD, VA, PA).
    # general_auto off (owner's choice 2026-12-12): nothing is read or written by the hourly run; editors press
    # "Get news" on General News Review (or Write draft on the General Daily Desk). On: the hourly run reads the
    # websites after the Potomac24 list and writes drafts, capped so Potomac24 drafts go first.
    general_news_enabled: bool = True
    general_auto: bool = False
    general_max_drafts_per_run: int = 10
    general_lookback_hours: int = 12  # only news this recent is written automatically; the rest waits listed
    # Maryland MedTech news (services/medtech_news.py): with automatic news on, the organizations' news pages are read
    # every few hours (they change little) and a few drafts written per hourly run, after Potomac24's. LinkedIn and
    # Facebook posts are read only with Get social posts (Apify credit).
    medtech_auto: bool = True
    medtech_scan_hours: int = 6
    medtech_max_drafts_per_run: int = 3
    medtech_lookback_hours: int = 168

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
    def freemodel_keys(self) -> list[str]:
        return _split_keys(self.freemodel_api_key, self.freemodel_api_keys)

    @property
    def bynara_keys(self) -> list[str]:
        return _split_keys(self.bynara_api_key, self.bynara_api_keys)

    def bynara_model_list(self, tier: str) -> list[str]:
        return _split_keys(self.bynara_models_smart if tier == "smart" else self.bynara_models_fast)

    @property
    def tokenharbor_keys(self) -> list[str]:
        return _split_keys(self.tokenharbor_api_key, self.tokenharbor_api_keys)

    def tokenharbor_model_list(self, tier: str) -> list[str]:
        return _split_keys(self.tokenharbor_models_smart if tier == "smart" else self.tokenharbor_models_fast)

    @property
    def openrouter_keys(self) -> list[str]:
        return _split_keys(self.openrouter_api_key, self.openrouter_api_keys)

    def freemodel_model_list(self, tier: str) -> list[str]:
        return _split_keys(self.freemodel_models_smart if tier == "smart" else self.freemodel_models_fast)

    def openrouter_model_list(self, tier: str) -> list[str]:
        return _split_keys(self.openrouter_models_smart if tier == "smart" else self.openrouter_models_fast)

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
