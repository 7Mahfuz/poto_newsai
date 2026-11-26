# NewsAI — Codebase Review & Findings

> **Review Scope:** Full read-only inspection of backend, worker, tests, frontend, deployment config, and local logs. No application code was modified.
> **Reviewed:** 2026-11-26

---

## 1. Baseline Verification Results

| Check | Command | Result | Notes |
| --- | --- | --- | --- |
| Backend tests | `python -m pytest -p no:cacheprovider -q` | **28 passed** (27.98s) | Includes DB integration test `test_generate_db.py` against `.env` DB |
| Frontend typecheck | `tsc --noEmit -p tsconfig.app.json` | **0 errors** | Clean TypeScript compile |
| Frontend lint | `npm run lint` (`oxlint`) | **0 errors, 4 warnings** | 3 `react/only-export-components`, 1 `react/purity` |
| DB snapshot | Read-only SQLAlchemy query | **0 sources / 0 raw / 0 drafts** | Connected DB currently has an empty dataset |

### Installed Core Package Versions (`backend/.venv`)
- `google-genai`: `3.6.1` (`client.models.generate_images` and `generate_content` available)
- `groq`: `1.7.0`
- `trafilatura`: `2.4.0`

---

## 2. Architecture Strengths

- **Fact-sheet isolation & anti-copying defenses:** Raw prose is distilled into structured JSON fact sheets (`backend/app/services/writer.py`) before drafting, checked via quote-aware 5-gram overlap (`backend/app/services/originality.py`), verified by a separate LLM fact-check, and presented side-by-side with color-coded claim provenance (`fact_map`) in `frontend/src/pages/Review.tsx`.
- **Resilient multi-key / multi-provider LLM router:** `backend/app/services/llm/router.py` and `keypool.py` handle per-key RPM pacing, automatic cooldowns on 429/403/401/503, and seamless provider fallback (`gemini_web` → `gemini` / `groq`).
- **Polite fetching & bot-block handling:** `backend/app/services/fetch/http.py` respects `robots.txt`, paces per-domain hits (`PER_DOMAIN_DELAY = 1.5s`), trips per-host circuit breakers on repeated timeouts/refusals, and falls back to RSS feed summaries when pages block bots.
- **Editorial UI quality:** Crisp responsive workspace (`frontend/src/pages/*`) with light/dark warm editorial theme, live pipeline stepper, source feed preview testing, versioned prompt editor, and `Ctrl+K` command palette.

---

## 3. Backend Bugs & Reliability Findings

### High Impact
1. **Gemini embedding batch size >100 limit (`backend/app/services/cluster.py:38`, `backend/app/services/llm/gemini.py:54-65`)**
   - `cluster_new_articles` sends all pending `RawArticle` items (`status == "extracted"`, `cluster_id is None`) in one `embed_texts(...)` batch.
   - Gemini's `embed_content` rejects batches larger than 100 items, causing an exception and falling back to hashed bag-of-words (`"local"`).
   - Because `cluster.py:46` filters `StoryCluster.embedding_provider == provider`, `"local"` fallback articles never match existing `"gemini"` clusters and split into separate duplicate clusters.

2. **Cluster centroid weight drift (`backend/app/services/cluster.py:57-68`)**
   - When adding a new article to an existing cluster, `members.setdefault(cid, [centroids[cid]])` initializes the cluster's history as a single vector (weight 1) regardless of how many articles already form that cluster.
   - `mean_vector(members[cid])` therefore gives every newly arriving article ~50% weight, drifting the centroid toward the latest arrival.

3. **Generated clusters stop receiving new articles (`backend/app/services/cluster.py:45`, `backend/app/services/writer.py:197`)**
   - Once `generate_for_cluster` sets `cluster.status = "generated"`, `cluster_new_articles` (`StoryCluster.status.in_(["collecting", "ready"])`) excludes it from matching.
   - Subsequent articles about the same ongoing event from additional outlets cannot join the existing story and instead create fragmented duplicate clusters.

4. **Draft deletion leaves `StoryCluster.status` stale (`backend/app/api/articles.py:135-139`)**
   - `delete_article` deletes the `GeneratedArticle` row without resetting `cluster.status` from `"generated"` back to `"ready"` or `"collecting"`.
   - `Stories.tsx` continues displaying `"Draft written"` even when `generated_id` is `null`, and `mark_ready_clusters` will not re-queue the cluster automatically.

5. **Originality rewrite failure aborts draft & lacks context (`backend/app/services/writer.py:99-105,152-158`, `backend/app/services/prompts_store.py:36-38`)**
   - If `rewrite_article` raises `LLMError` (e.g., temporary rate limit), `generate_for_cluster` fails the entire story rather than keeping the initial draft with `detail["flagged"] = True`.
   - `rewrite_article` receives only the article JSON — not the specific overlapping `copied_runs` or underlying fact sheets.
   - `GeneratedArticle.prompt_version` (`writer.py:182`) only records the `writer` prompt version, not `facts`, `rewrite`, or `factcheck`.

6. **Timezone corruption in article date extraction (`backend/app/services/extract.py:38`)**
   - `datetime.fromisoformat(data["date"]).replace(tzinfo=timezone.utc)` overwrites non-UTC timezone offsets (e.g., `-05:00` becomes `+00:00` without shifting the hour) instead of converting via `.astimezone(timezone.utc)`.

### Medium Impact
7. **Thread-unsafe shared HTTP state & unbounded robots cache (`backend/app/services/fetch/http.py:15-17,78,82-83`)**
   - `_robots_cache` and `_timeouts` are module-level dicts mutated without `_lock` across concurrent FastAPI `/api/sources/test` requests and background pipeline threads.
   - `reset_breakers()` clears `_timeouts` globally when a pipeline run starts, and `_robots_cache` never expires stale `robots.txt` entries.

8. **Local daemon thread & error-handler DB fragility (`backend/app/api/pipeline.py:43-50`, `backend/app/services/pipeline.py:167-176,202-210`)**
   - When `GITHUB_TOKEN`/`GITHUB_REPO` are unset, `_start_local` runs `execute()` in a daemon `threading.Thread`. If the API host sleeps/restarts mid-run or DB drops inside `execute`'s `except` block (`db.rollback()` / `db.get()`), `PipelineRun` remains `"running"` and blocks runs with `409 Conflict` for 45 minutes (`STALE_RUN`).

9. **Split-brain key-rotation telemetry (`backend/app/services/llm/keypool.py`, `backend/app/api/settings.py:65`)**
   - `KeyPool` call counts and cooldowns live only in memory per process. The Settings page on the Render API does not see rate limits or calls from hourly GitHub Actions worker runs, and each worker starts with empty cooldown memory.

10. **Global `content_hash` dedup side effect on syndication (`backend/app/services/pipeline.py:127-130`)**
    - Exact `content_hash` matches across different outlets mark the second article `"duplicate"`, omitting it from clustering. This prevents fake 2-source corroboration on syndicated AP/wire copy, but also keeps co-published identical releases single-source.

11. **Minor API efficiency & accuracy issues**
    - `backend/app/api/stories.py:66-81`: `ignore_story` and `get_raw` use `db.get(...)` without `selectinload`, causing extra lazy queries in `_cluster_out`.
    - `backend/app/api/dashboard.py:41,61`: `series` formats UTC `"%H:00"` strings rather than ISO timestamps for local browser formatting, and `next_run_at` hardcodes `:00` even though `.github/workflows/pipeline.yml:7` schedules `:05`.
    - `backend/app/services/pipeline.py:139`: `Source.articles_count` increments per extracted/duplicate item and is never decremented on cleanup/deletion.

---

## 4. Image Extraction & AI Image Findings

1. **Source images are already captured, but marked `safe: False` (`rss.py:31-40`, `extract.py:46`, `images.py:122-135`, `writer.py:131,162`)**
   - Feed media tags and `trafilatura` (`og:image`) populate `RawArticle.image_url`. Up to 4 source URLs are added to `image_candidates` with `provider="source"`, `license="Copyrighted"`, `safe=False`.
   - `writer.py` never auto-selects `safe=False` images; `Review.tsx` renders them faded/grayscale as `"reference"` and prompts for rights confirmation if clicked.

2. **Public-domain sources are not distinguished (`backend/app/api/sources.py:86-90`, `backend/app/services/images.py:124-133`)**
   - Suggested US government sources (`NASA`, `NOAA`, `SEC`, `The White House`) generally publish public-domain imagery, yet all source images are treated identically as copyrighted.

3. **RSS & sitemap extraction gaps (`backend/app/services/fetch/rss.py:31-40`, `backend/app/services/fetch/website.py:52-72`)**
   - `_entry_image` only checks double-quoted `<img src="...">` inside `entry.summary`, missing `entry.content`, single-quoted `src='...'`, relative URLs, and 1x1 pixel/icon filtering.
   - `from_news_sitemap` ignores `<image:image><image:loc>`.
   - Source images are hotlinked directly without caching, so anti-hotlink rules or expiring CDN URLs cause broken thumbnails (handled quietly by `SafeImg` in `frontend/src/components/ui.tsx:41-51`).

4. **Gemini API image generation is not free-tier**
   - Although `google-genai 3.6.1` exposes `generate_images` and `generate_content`, Google AI Studio free-tier API keys return 429 `limit: 0` for image generation models (`gemini-2.5-flash-image` / Imagen) and require paid billing (~$0.039/image). Free-tier AI image generation requires Cloudflare Workers AI, Hugging Face Inference, or a compatible `GEMINI_WEB_URL` proxy endpoint.

---

## 5. Security & Configuration Findings

- **Insecure default credentials (`backend/app/config.py:13-15`, `backend/app/main.py:37-41`):** Fallback values `admin@newsai.local` / `change-me` / `dev-secret-change-me` are accepted silently if `.env` omits them, and `POST /api/auth/login` has no rate limiting.
- **Unvalidated feed/sitemap URL schemes (`backend/app/services/fetch/rss.py:62`, `backend/app/services/fetch/website.py:69`):** `RawArticle.url` from RSS or sitemaps is not restricted to `http://` / `https://` before being rendered into `<a href={source.url}>` in `Review.tsx:284` and `Stories.tsx:121`.
- **Single-user auth & `localStorage` JWT (`frontend/src/lib/api.ts:16,34-45`):** Only one env-defined admin account exists, and client-side code does not validate token expiration before receiving a 401.

---

## 6. Frontend Bugs, UX & Lint Findings

1. **`oxlint` warnings & Fast Refresh crash (`frontend/.web.log:121-143`)**
   - `frontend/src/lib/theme.tsx:60,75`: exporting `useTheme` and `usePalette` alongside `ThemeProvider` broke React Fast Refresh in dev (`NotFoundError: removeChild`).
   - `frontend/src/main.tsx:16`: local `ThemedToaster` triggers `react/only-export-components`.
   - `frontend/src/pages/Dashboard.tsx:33`: `new Date().toLocaleDateString(...)` in render triggers `react/purity` and disables React Compiler optimization for the component.

2. **`ReviewDesk` remount discards unsaved work (`frontend/src/pages/Review.tsx:37,520`)**
   - `<ReviewDesk key={q.data.id + q.data.updated_at}>` unmounts and remounts the entire review screen whenever `updated_at` changes (topic change, image pick, save, approve).
   - Any unsaved `reviewer_notes`, `Regenerate` form inputs, and expanded `SourceCard` states are wiped immediately.

3. **`Queue` search & pagination state drift (`frontend/src/pages/Queue.tsx:28-41`)**
   - Search query `q` is read from URL params on initial render but omitted from `go()`, so changing status/topic/page drops `q` from the URL, and typing a new search does not reset `page` back to `1`.

4. **Incomplete cache invalidation & error handling**
   - `Review.tsx:200-206`: draft deletion lacks `try/catch` / loading state and doesn't invalidate `['article-counts']`, `['dashboard']`, or `['stories']`.
   - `Sources.tsx:124-131`: source deletion has no `onError` handler; `saveM` doesn't invalidate `['dashboard']` or `['suggested']`.
   - `Review.tsx:147-152`: edit mode only allows editing `headline`, `dek`, and `body_md`, even though backend `ArticlePatch` supports `summary`, `key_points`, `tags`, and `image_credit`.
   - `Review.tsx:500`, `Sources.tsx:185`, `Settings.tsx:143`: destructive/risky prompts use native `window.confirm()`.

5. **Minor UI polish (`frontend/src/pages/Settings.tsx:52,81`)**
   - Line 52 renders `Gemini ·1 key` (missing space after `·`).
   - Line 81 applies CSS `capitalize` to `gemini_web`, displaying `Gemini_web`.

---

## 7. Infrastructure & Testing Gaps

- **No schema migrations (`backend/app/db.py:38`):** Uses `Base.metadata.create_all(engine)` (no Alembic), so adding columns/tables or altering `embedding_dim` will not migrate existing Postgres databases.
- **Missing DB indexes (`backend/app/models.py:49-62`):** `story_clusters.first_seen`, `story_clusters.updated_at`, and `pgvector` HNSW/IVFFlat index on `centroid` are absent.
- **No publishing destination:** `status = "published"` updates the DB row only; no public feed, reader page, or CMS webhook exists yet.
- **Test & CI coverage gaps:** No automated tests cover `backend/app/api/*.py`, `auth.py`, `website.py`, `extract.py`, `cluster.py`, `images.py`, `pipeline.py`, or any frontend component/page; no CI workflow runs checks on push/PR.
