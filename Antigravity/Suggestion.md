# NewsAI — Feature Roadmap & Suggestions

> **Context:** Curated recommendations and design plans derived from the codebase review in [Findings.md](./Findings.md) and interactive scoping. No application code has been modified.

---

## Priority Overview

| Track | Focus | Payoff |
| --- | --- | --- |
| **Track A** | Bug-Fix & Hardening Quick Wins | Fixes data corruption, cluster splitting, UI state loss, and lint warnings |
| **Track B *(Selected)*** | **AI Editorial & Image Pipeline** (3 sequential sub-projects) | Context-driven AI images, self-fixing drafts, and living story updates |
| **Track C** | Publishing & Multi-Channel Output | Turns `"published"` into a public reader site, RSS/JSON feeds, CMS push, and daily briefings |
| **Track D** | Newsroom Ergonomics & Infra | Keyboard triage, Alembic migrations, persistent key telemetry, and CI |

---

## Track A — Quick-Win Bug Fixes (Recommended Before / Alongside New Features)

1. **Clustering & Extraction Fixes**
   - Batch `GeminiProvider.embed()` calls in chunks of ≤100 (`backend/app/services/llm/gemini.py`).
   - Store/track `StoryCluster.article_count` (or compute centroid across all cluster articles) so new arrivals don't get 50% centroid weight (`backend/app/services/cluster.py`).
   - Fix `extract.py` date parsing to convert aware datetimes via `.astimezone(timezone.utc)` instead of `.replace(tzinfo=timezone.utc)`.
   - Reset `StoryCluster.status` when its `GeneratedArticle` is deleted (`backend/app/api/articles.py`).
2. **Safety & Concurrency**
   - Guard `_robots_cache` (with TTL) and `_timeouts` with `_lock` in `backend/app/services/fetch/http.py`.
   - Enforce `http://` / `https://` URL scheme validation in `rss.py` and `website.py`.
   - Warn or refuse startup in non-dev environments if `JWT_SECRET` / `ADMIN_PASSWORD` use default placeholders, and add basic login rate-limiting.
3. **Frontend Fixes**
   - Resolve all 4 `oxlint` warnings (`theme.tsx`, `main.tsx`, `Dashboard.tsx`) so Fast Refresh works cleanly.
   - Replace `key={q.data.id + q.data.updated_at}` in `Review.tsx` with targeted state syncing so `updated_at` changes don't wipe unsaved reviewer notes or open panels.
   - Sync `q` in `Queue.tsx`'s `go()` helper and reset `page` to `1` on search changes.
   - Add error handling + full query invalidations (`['article-counts']`, `['dashboard']`, `['stories']`) on draft delete and source mutations; expose `summary`, `key_points`, `tags`, and `image_credit` in Review's edit mode.

---

## Track B — AI Editorial & Image Pipeline (3 Sub-Projects in Order)

### Sub-Project 1: AI Editorial & Source Images *(Requirements Locked In)*

#### Locked-In Decisions
1. **Provider strategy:** Free-tier / provider-agnostic router (`cloudflare_ai` Workers AI Flux-1-Schnell/SDXL, `huggingface`, optional `gemini_web` proxy, optional paid `gemini`).
2. **Storage:** **Supabase Storage** bucket (`SUPABASE_URL` + `SUPABASE_SERVICE_KEY`) with automatic fallback to a Postgres `media_assets` table (`/api/media/{id}`) in local Docker dev.
3. **Trigger workflow:** **Hybrid** — auto-generate an AI editorial illustration only when Pexels/Unsplash/Wikimedia/public-domain sources return **0 safe images**, plus an on-demand **"Generate AI image"** button (with editable prompt) on the Review page.
4. **Source image handling:** Keep commercial outlet photos `safe: false` (reference-only), add a per-source `images_public_domain` flag (e.g., NASA, NOAA, SEC, White House) with third-party wire-credit filtering (`AP`, `Getty`, `Reuters`, `AFP`), and fix RSS/sitemap image extraction gaps.

#### Three Architectural Approaches (Trade-Offs)

- **Approach 1 *(Recommended)*: Dedicated `ImageRouter` + Separate `image_prompt` + Pluggable Storage**
  - *Source extraction upgrades:* Parse `entry.content`, single-quoted `src`, relative URLs (`urljoin`), scheme validation, and ignore 1x1 pixels in `rss.py`; parse `<image:image><image:loc>` in `website.py`; add `Source.images_public_domain: bool`.
  - *Context-to-visual prompt:* New versioned prompt key `image_prompt` in `prompts_store.py` (editable in Settings). Reads cluster fact sheets (`headline_topic`, `where`, `when`, `facts`, `category`) and outputs `{ "prompt", "style", "alt_text" }`. Enforces strict newsroom guardrails: symbolic/editorial illustration style, no likenesses of real people, no fabricated documentary scenes, no embedded text/logos, 16:9 landscape aspect ratio.
  - *Provider router:* `backend/app/services/images_gen/router.py` over plain `httpx` + `KeyPool` cooldowns (`cloudflare_ai` → `huggingface` → optional `gemini_web` / paid `gemini`).
  - *Storage:* Upload PNG/WebP via REST to Supabase Storage (no heavy SDKs) or fallback `media_assets` table (`GET /api/media/{id}`).
  - *Disclosure & UX:* Append candidate with `provider="ai_generated"`, `safe=True`, `credit="AI-generated editorial illustration (NewsAI)"`. Add `POST /api/articles/{id}/generate-image` and prompt-editable controls inside `ImagePicker` (`Review.tsx`).
  - *Trade-offs:* Clean separation matching `LLMRouter` and Settings prompt tabs; adds 1 LLM text call only when AI image generation runs, plus small schema additions.

- **Approach 2: Fold `image_prompt` into the `writer` Prompt JSON**
  - Same `ImageRouter`, storage, and source extraction upgrades, but `writer` emits `"image_prompt"` alongside `body_md`.
  - *Trade-offs:* Saves 1 LLM RPM call per fallback image, but couples prose tuning with visual art direction and still requires separate prompting when regenerating in Review.

- **Approach 3: On-Demand Review Generation Only + Supabase Storage Only**
  - Keep the hourly worker stock/source-only; generate AI images strictly when clicked in Review.
  - *Trade-offs:* Zero background quota spent on rejected drafts and no `media_assets` fallback table, but drafts without stock matches arrive blank in Queue and local Docker dev requires Supabase credentials.

---

### Sub-Project 2: Self-Fixing Rewrites, Fact-Check Repair & Prompt Feedback

1. **Targeted Originality & Fact-Check Repair**
   - Pass exact `originality_detail.copied_runs`, `fact_check.unsupported`, and the cluster's `_fact_sheets` into `rewrite_article` so the LLM repairs only problematic phrasing/claims instead of rewriting blindly.
   - If rewrite fails (`LLMError`), preserve the original draft with `flagged=True` instead of failing the cluster.
   - Add an on-demand **"Fix flagged issues"** action on the Review screen.

2. **Inline Claim Provenance & Rewrite Diffs**
   - Allow clicking/hovering claims or sentences in the draft proof (`Review.tsx`) to highlight the exact supporting facts/quotes in the left-hand source cards.
   - Store previous draft version on regeneration (or temporary snapshot) to display a **before vs. after word diff**.

3. **Prompt-Version Scorecard & Feedback Loop**
   - You already collect `GeneratedArticle.rating` (`+1`/`-1`), `reviewer_notes`, `prompt_version`, `originality_score`, and `fact_check.verdict`.
   - Surface a **Prompt & Model Scorecard** in `Settings.tsx` showing approval rate, thumbs-up ratio, fact-check pass rate, and average originality per `(prompt_key, version)` and `model_used`.
   - Add an AI-assisted **"Suggest prompt improvements"** tool that summarizes patterns from `-1` drafts and `reviewer_notes`.

---

### Sub-Project 3: Living Stories & Smarter Clustering

1. **Attach New Reporting to Already-Generated Clusters**
   - Allow `cluster_new_articles` (`cluster.py:45`) to match incoming articles against recent `"generated"` clusters (within `cluster_window_hours`), instead of isolating them into new duplicate clusters.
   - Track `StoryCluster.last_generated_at` (or compare `max(raw_articles.fetched_at)` vs `generated_articles.updated_at`).

2. **"New Reporting Arrived" Refresh Workflow**
   - Flag drafts in Queue & Review when new outlet articles arrive after generation.
   - Add **"Update draft with new reporting"** to merge newly extracted fact sheets into the existing draft and highlight what changed.

3. **Urgency & Velocity-Based Readiness**
   - Replace the uniform 6-hour single-source wait (`single_source_after_hours`) with configurable rules: e.g., mark `ready` immediately for trusted primary/gov sources (`NASA`, `SEC`, `NOAA`, `White House`) or high multi-article velocity, while keeping the delay for speculative single-outlet items.
   - Use `pgvector` cosine distance queries (`<=>` with an HNSW index) for scaling open-cluster matching and cross-day follow-up story linking.

---

## Track C — Publishing & Distribution (Future Expansion)

- **Public Reader Portal & Syndication Feeds:** Expose `status = "published"` articles via public read-only endpoints (`/public/articles`, `/public/rss.xml`, `/public/sitemap.xml`) or a dedicated public frontend route with full outlet attribution and AI-image disclosure.
- **CMS & Webhook Connectors:** Push on publish to Ghost, WordPress, Slack/Discord, custom webhooks, or static-site Git repositories (Markdown frontmatter + image).
- **Daily Briefing / Newsletter Composer:** Select 5–10 approved stories and synthesize a cohesive morning briefing (HTML + Markdown) for Substack/Buttondown.
- **Social Pack Generator:** Generate headline A/B variants, X/Bluesky threads, LinkedIn summaries, and branded OG social image cards.

---

## Track D — Newsroom Ergonomics & Infrastructure (Future Expansion)

- **Keyboard-First Review & Batch Triage:** Shortcuts in Queue/Review (`J`/`K` next/prev, `A` approve, `R` reject, `E` edit, `G` rewrite), multi-select bulk actions, and scheduled `publish_at` timestamps.
- **Watchlists, Beat Filtering & Cross-Outlet Angle Comparison:** Priority keyword alerts, early topic filtering before spending LLM tokens on irrelevant wires, and a compact comparison card showing what each outlet emphasized or disputed.
- **Persistent KeyPool Telemetry:** Move key call counts and cooldown timestamps into Postgres (`app_settings` or a `key_metrics` table) so GitHub Actions workers and Render API share real quota state.
- **Database Migrations & CI:** Adopt Alembic migrations instead of `Base.metadata.create_all`, add API/pipeline/frontend tests, and add a GitHub Actions CI check running `pytest`, `oxlint`, `tsc`, and `vite build`.
