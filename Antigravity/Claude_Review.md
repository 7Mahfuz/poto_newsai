# NewsAI — Second Review of Antigravity's Findings & Suggestions

> **Reviewer:** Claude (independent re-scan, 2026-11-26). Read-only, no application code changed.
> **Method:** Re-read every backend module, the main frontend pages, CI/deploy config, tests, and logs; re-ran `oxlint` and `tsc`; ran one throwaway SQLAlchemy reproduction (in a temp folder, not the project DB) to confirm the source-deletion bug.
> **Companion to:** [Findings.md](./Findings.md) · [Suggestion.md](./Suggestion.md)

---

## 1. Verdict on Antigravity's Findings

Overall the review is accurate. Every finding I checked is in the code at or near the cited lines. My main corrections are to **severity**: a few "High" items are rarer than stated, and a few real problems are missing (section 2).

| # | Antigravity finding | Verified? | My severity | Notes |
|---|---|---|---|---|
| 3.1 | Gemini embed batch > 100 | ✅ code path real | **Low** (was High) | `MAX_EXTRACT_PER_RUN = 80` keeps a normal run under 100. You only go over after a crashed cluster step leaves a backlog. The **provider split** it describes is the real issue: *any* temporary embed failure → `"local"` vectors → separate cluster set. **Medium.** |
| 3.2 | Centroid drift (`setdefault(cid, [centroid])`) | ✅ | Medium | Agreed. Each new arrival gets about 50% weight, and a second arrival in the same run gets about 33%. |
| 3.3 | Generated clusters stop receiving articles | ✅ | Medium | Agreed. This is a design gap rather than a bug. |
| 3.4 | Draft delete leaves cluster `"generated"` | ✅ | **Low** | The UI still shows **Write draft** when `generated_id` is null, so recovery works. Only the label is stale. |
| 3.5 | Rewrite `LLMError` fails the whole cluster | ✅ | Medium | The cluster becomes `failed` and is retried hourly. Facts are cached, so a retry costs about 4 LLM calls, not 6+. See my finding N2 (endless retries). |
| 3.6 | `.replace(tzinfo=utc)` in extract | ✅ code | **Low** (was High) | trafilatura normally returns **date-only** strings (`YYYY-MM-DD`), so an offset is rarely lost. The real effect: dates become midnight UTC, so "x hours ago" can be off by up to a day. It only applies when the feed had no date. Still worth the one-line `.astimezone()` fix. |
| 3.7 | Unlocked `_robots_cache` / `_timeouts` | ✅ | Low | Single dict ops are atomic under the GIL, so the practical risk is small. The real hazard is `reset_breakers()` firing from a second concurrent run (see N5). |
| 3.8 | Daemon thread / stuck `running` | ✅ | Low–Med | It self-heals after `STALE_RUN` (45 min). Note that `/api/pipeline/trigger` **always** runs locally, even when GitHub dispatch is configured. |
| 3.9 | KeyPool telemetry split-brain | ✅ | Low | One real effect: each hourly worker starts with empty cooldowns, so it retries keys whose daily quota is already used up. |
| 3.10 | `content_hash` dedup on syndication | ✅ | n/a | A deliberate trade-off, not a bug. |
| 3.11 | Minor API items (lazy loads, `:00` vs `:05`, `articles_count`) | ✅ | Nit | All confirmed. `pipeline.yml:7` is `5 * * * *`, but `dashboard.py:61` assumes `:00`. |
| 4.1–4.3 | Source images `safe:false`; no public-domain flag; RSS/sitemap image gaps | ✅ | Low–Med | All confirmed. |
| 4.4 | Gemini image generation not on free tier | ✅ (external) | — | Google's developer forum ([1](https://discuss.ai.google.dev/t/free-tier-api-image-generation/177423), [2](https://discuss.ai.google.dev/t/i-keep-getting-429-on-image-generation-requests/116437)) and the [rate-limit docs](https://ai.google.dev/gemini-api/docs/rate-limits) show free-tier image quota at 0 / billing required through 2026. Third-party claims of a free quota are unverified. Check `ai.dev/rate-limit` for your own project before building on this. |
| 5 | Insecure default creds, no login rate-limit | ✅ | **Medium** | `render.yaml` generates `JWT_SECRET` but **not** `ADMIN_PASSWORD`. If that is left unset on Render, `change-me` is live on a public URL. |
| 5 | Feed URL scheme not validated → `<a href>` | ✅ | **Low** | React 19 blocks `javascript:` URLs in `href`, so XSS through this path is mostly neutralized. The more serious problem with untrusted feed URLs is **SSRF** (N6). |
| 5 | localStorage JWT, single user | ✅ | Low | A normal prototype trade-off. |
| 6.1 | 4 oxlint warnings / Fast Refresh crash | ✅ re-ran | Low | `oxlint`: 0 errors, 4 warnings (identical). `tsc`: clean. |
| 6.2 | `ReviewDesk` remount wipes state | ✅ | **Medium–High** | Worse than described. Changing the **topic** or picking an **image** while in **Edit text** mode saves → `updated_at` changes → the remount **throws away the unsaved headline/body edits**. That is real lost work. |
| 6.3 | Queue `q` / page drift | ✅ | Low | Confirmed. |
| 6.4 | Missing invalidation / error handling | ✅ | Medium | Confirmed. Missing `onError` on source delete hides N1. |
| 6.5 | `Gemini ·1 key`, `Gemini_web` | ✅ | Nit | Confirmed. |
| 7 | No migrations, missing indexes, no publish target, test/CI gaps | ✅ | Medium | Confirmed. See section 3 on why migrations must come **before** Track B. |

---

## 2. New Findings (not in Antigravity's review)

Each finding below lists its trigger, its effect, and a suggested fix.

### High

**N1. Deleting a source that has articles fails with a 500. Verified by reproduction.**
- `models.py:46`: `Source.articles` has no `cascade="all, delete-orphan"` and no `passive_deletes=True`. On `db.delete(src)` (`api/sources.py:48-52`), SQLAlchemy loads the children and runs `UPDATE raw_articles SET source_id = NULL`. `source_id` is NOT NULL, so this raises an `IntegrityError` and the request returns 500. The DB-level `ondelete="CASCADE"` never gets a chance to run.
- A replica of the mapping on SQLite gives: `IntegrityError: NOT NULL constraint failed: raw_articles.source_id`.
- `Sources.tsx` `del` mutation has no `onError`, so the user sees **nothing happen**.
- The DB integration test cleans up with raw `DELETE FROM sources` SQL, which is why this never surfaced.
- **Fix:** `relationship(back_populates="source", cascade="all, delete-orphan", passive_deletes=True)`, plus an `onError` toast.

**N2. Approve and Publish have no gate, and the checks go stale after manual edits.**
- `review_article` (`api/articles.py:110-118`) accepts `publish` from **any** status, even when `fact_check.verdict == "fail"` or `originality_detail.flagged`.
- The Review UI shows a red warning but the **Approve** button is fully active (`Review.tsx:336-338`).
- After **Edit text → Save**, originality and fact-check are **not re-run**. The green "Every claim traced" badge then describes text that no longer exists.
- **Fix:** re-run `originality.check` (cheap, no LLM) on body save and mark the fact-check `stale`. Require a confirm, or block approval, while the verdict is `fail` / flagged / stale.

**N3. Regenerating an approved or published article silently moves it back to `draft`.**
- `writer.py:183` always writes `status="draft"`, and the **Rewrite with AI** card is shown for every status.
- Regenerating a published story unpublishes it without warning.
- **Fix:** block regeneration on `published` (or ask for confirmation), or create a new revision instead.

### Medium

**N4. Failed clusters are retried forever, and `collecting` clusters never expire.**
- `cluster.py:84-85`: `retry_failed` has **no attempt cap and no age bound**. A cluster that always fails (for example, a writer that keeps returning an empty body) uses LLM quota every hour for good.
- The candidate query also has no `first_seen` window. Old `collecting` clusters that never got full text are re-scanned every run, with an N+1 lazy load of `c.articles` each time.
- **Fix:** add `attempts` / `last_error` columns, give up after N attempts, and restrict candidates to `first_seen >= now - cluster_window_hours`.

**N5. Two pipeline runs can overlap, which can create duplicate drafts.**
- `start_run` (`services/pipeline.py:167-176`) does check-then-insert with no lock. The GitHub `concurrency` group only serializes GitHub runs. The external cron `/trigger`, local **Run now**, and the hourly Action can still overlap.
- Two runs can then call `generate_for_cluster` on the same `ready` cluster. Nothing makes `generated_articles.cluster_id` unique, so you get **two drafts for one story**.
- **Fix:** take `pg_try_advisory_lock(<const>)` for the length of a run, or add a partial unique index on `pipeline_runs(status) WHERE status='running'`.

**N6. SSRF through feed-supplied URLs.**
- `polite_get` (`fetch/http.py:86-102`) fetches any URL a third-party feed or sitemap lists, with `follow_redirects=True` and no private-address check. It also checks robots.txt only on the *first* host, not the redirect target.
- A compromised or malicious feed could point the extractor at `169.254.169.254`, `localhost`, or internal hosts on Render or the Actions runner. The fetched text is then stored and shown in the UI.
- **Fix:** allow only `http`/`https`, resolve the hostname and reject private, loopback and link-local addresses (re-check after each redirect), and cap redirects.

**N7. Dependencies are unpinned, and the hourly worker reinstalls them on every run.**
- `requirements.txt` uses only `>=`. The venv already runs `google-genai 3.6.1` (spec `>=1.0`) and `groq 1.7.0` (spec `>=0.13`), i.e. several major versions past the spec.
- GitHub Actions runs `pip install -r requirements.txt` every hour, so an upstream breaking release can stop the pipeline overnight.
- `tenacity` and `python-multipart` are unused, and `pytest` ships in the production image.
- **Fix:** pin exact versions (a `requirements.lock` / `pip-compile` file) and split out `requirements-dev.txt`.

**N8. Config differs between environments: the worker runs different settings from the API.**
- Your `.env` sets `MAX_ITEMS_PER_SOURCE`, `MAX_CLUSTERS_PER_RUN`, `ORIGINALITY_MAX_OVERLAP`, `GEMINI_MODEL`, the `GROQ_MODEL_*` names, `*_RPM` and `GEMINI_WEB_MODEL`. Neither `pipeline.yml` nor `render.yaml` passes any of these.
- So the **hourly production worker uses code defaults**, while local and manual runs use your tuned values.
- The frontend also hard-codes the 0.12 overlap threshold (`Review.tsx:291,455`) instead of reading it from `/api/settings/config`.
- **Fix:** pass the same set of variables in both files, and expose the threshold through the config endpoint.

**N9. The originality gate can be bypassed with quotation marks.**
- `originality.py:11,45` removes **every** quoted span of up to 200 characters before comparing, with no limit on the count. A draft that wraps copied sentences in quotes scores as "original".
- **Fix:** cap the number of excluded quote words (for example, at most 2 quotes or 15% of words). Otherwise, count quoted text but report it separately.

**N10. The `gemini_web` provider depends on a consumer Gemini account (business risk).**
- It is first in every route (`router.py:92-98`) and works on Google web-session cookies.
- Automated use of the consumer Gemini app likely breaks Google's terms of service. It also breaks without warning when the cookies expire.
- For a product that will publish, treat it as a dev-only convenience and make the official APIs the default. Do **not** build image generation on top of it (Suggestion Track B mentions this).

**N11. Running `pytest` writes to whatever `DATABASE_URL` points at.**
- `tests/test_generate_db.py` runs `init_db()` and then inserts and deletes rows in the DB configured in `.env`. That DB is often a hosted Supabase/Neon instance.
- **Fix:** use a separate `TEST_DATABASE_URL`, and skip the test when it is unset.

### Low

- **N12. No React error boundary.** Any render error blanks the whole app; `.web.log` shows React suggesting one. Add an error boundary at the route level.
- **N13. `parse_json` can return a list or a string.** Then `data.get` raises an `AttributeError`, which is not an `LLMError`, and the cluster is marked failed. Validate `isinstance(dict)` in `router.parse_json`.
- **N14. Untrusted outlet text goes straight into the `facts` prompt (prompt injection).** Human review mitigates this. However, the fact-check compares against the same fact sheets, so an injected "fact" would pass. Wrap source text in delimiters and tell the model to treat it as data.
- **N15. Articles blocked at extract time with no usable feed summary are marked `failed` for good.** They are never retried.
- **N16. `ignore_story` toggles to `collecting` regardless of prior state.** Through the API, un-ignoring a cluster that already has a draft lets the pipeline write a second one. The UI hides this path, so it is API-only.
- **N17. The project folder is not a git repository**, even though deployment depends on GitHub Actions and Render. Run `git init`, commit, and push before starting the roadmap. This also makes the CI suggestion possible.

---

## 3. Review of Antigravity's Suggestion.md

### What I agree with
- **Track A first** is right. Please add **N1–N5, N7 and N8** to it; they matter more than several current Track A items.
- **Sub-project 2 (targeted repair plus the scorecard)** is the best value for the effort. The data (`rating`, `prompt_version`, `fact_check`, `originality_score`) already exists, so the scorecard is mostly a SQL `GROUP BY` and a table.
- The **image prompt guardrails** in Approach 1 (no real likenesses, no fabricated documentary scenes, no text or logos, a clear AI disclosure) are well chosen and should not be relaxed.

### What I would change

1. **Move Alembic out of Track D and in front of Track B.** Track B adds `Source.images_public_domain`, a `media_assets` table and `StoryCluster.last_generated_at`. `create_all()` creates *missing tables* but **never adds columns to existing tables**, so the first deploy would crash on any existing database. Migrations are a prerequisite here, not a nice-to-have.

2. **Do the free image wins before AI image generation.** That means the public-domain flag for gov sources, fixes to RSS/sitemap image parsing, and caching source thumbnails. These give *real* photos for many stories at zero cost and zero editorial risk. Then check how many drafts still have no safe image before building AI image generation.

3. **Use one storage backend, not two.** Supabase Storage plus a Postgres `media_assets` fallback doubles the code paths to test. Pick one:
   - Supabase Storage everywhere, using the local Supabase CLI for dev, or
   - Postgres `bytea` behind a single small interface.

4. **Make AI images opt-in per draft, not automatic.** Auto-generating spends quota on drafts that may be rejected, and an AI illustration on a news story is an editorial decision. I'd recommend Approach 3's trigger (the **Generate AI image** button) combined with Approach 1's architecture.

5. **Sub-project 3 (living stories) needs a decay rule.** If generated clusters stay open and the centroid keeps drifting (finding 3.2), ongoing topics such as a war, an election or a trial will snowball into mega-clusters. Fix 3.2 first, and add a time decay or a maximum cluster age when you re-open generated clusters.
   - **A pgvector HNSW index is premature** at this scale: a few hundred open clusters fit easily in Python. Add it only once you have measured a need.

6. **Track C (public portal) needs a legal check first.** Publishing AI rewrites of other outlets' reporting raises copyright, "hot news" and outlet-terms questions, and AI-content disclosure rules vary by state. Have counsel review it before any public endpoint goes live. The attribution footer is good but not enough on its own.

7. **Add N10 to the roadmap.** Decide whether `gemini_web` stays dev-only before more features depend on it.

### Suggested order
1. **Hygiene:** `git init` + push, pin dependencies (N7), keep worker and API config in sync (N8), test DB isolation (N11), basic CI (pytest + oxlint + tsc + build).
2. **Correctness:** N1, N2, N3, N4, N5, then Antigravity Track A (with 6.2 promoted).
3. **Alembic migrations.**
4. **Sub-project 2** (repair, scorecard, re-check on edit).
5. **Free image improvements**, then AI image generation behind an on-demand button.
6. **Sub-project 3** (living stories), after the centroid fix.
7. **Track C**, after the legal review.

---

## 4. Re-run Results

| Check | Result |
|---|---|
| `oxlint` | 0 errors, 4 warnings (same as Antigravity) |
| `tsc --noEmit -p tsconfig.app.json` | Clean |
| ORM delete repro (SQLite replica of `Source`/`RawArticle`) | `IntegrityError: NOT NULL constraint failed: raw_articles.source_id` → confirms N1 |
| `pytest` | **Not re-run on purpose.** It writes to the DB in `.env` (N11). |
| `.api.log` | Six unhandled `psycopg ConnectionTimeout` 500s (DB unreachable at the time). There is no friendly error handler. |
