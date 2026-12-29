# NewsAI: AI news desk (prototype)

NewsAI pulls US news from free RSS feeds and websites and groups articles about the same event across outlets. It then writes an **original** article from the extracted facts using Gemini and Groq (free tiers). Every draft waits for an admin to review it next to its sources, summary, fact check and originality score. Nothing is published automatically.

```
GitHub Actions (hourly) ─► worker: fetch → extract → cluster → write drafts
React admin (Vercel) ─► FastAPI (Render) ─► Postgres + pgvector (Supabase)
```

## How it avoids copying

1. **Facts, not prose.** Each source article becomes a structured fact sheet (Groq). The writer model (Gemini) only ever sees the fact sheets, never the outlets' text.
2. **Multi-source first.** Stories covered by 2+ outlets are written first. Single-source stories wait 6 hours for corroboration.
3. **Originality gate.** Word 5-gram overlap is measured against every source, excluding quotes. A draft that is too close is rewritten automatically once, and flagged to the admin if it is still too close.
4. **Fact check.** Every claim must trace back to a fact sheet. The review screen shows which outlet each claim came from.
5. **Images.** Only free-licensed images (Pexels, Unsplash, Wikimedia Commons) are auto-selected. Outlets' own photos are shown as "reference only".
6. **Credit.** Every article ends with "Based on reporting from …" plus links.

This lowers legal risk, but it does not remove it. Get a legal review before publishing publicly.

## Run locally

Requires Python 3.12+, Node 20+ and Docker.

```bash
cp .env.example .env              # add GEMINI_API_KEYS and/or GROQ_API_KEYS (comma-separated)
docker compose up -d db           # Postgres + pgvector on :5432

cd backend
python -m venv .venv && .venv/Scripts/activate     # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt                 # runtime deps (pinned) + pytest
uvicorn app.main:app --reload --port 8000          # creates tables on start

cd ../frontend
npm install
npm run dev                                         # http://localhost:5173 (proxies /api to Render; use `npm run dev:local` for :8000)
```

Sign in with `ADMIN_EMAIL` / `ADMIN_PASSWORD` from `.env` (the master admin; add other people on **Users**), add sources on **Sources** (use **Test source** first), then click **Run pipeline now**.

Useful commands (from `backend/`):

| Command | What it does |
| --- | --- |
| `python -m app.worker.run_pipeline --force` | One full pipeline pass, ignoring source intervals |
| `python scripts/seed_demo.py` / `--remove` | Add or remove a fictional demo draft (no AI keys needed) |
| `python -m pytest -q` | Unit + API tests (in-memory SQLite, no setup needed) |
| `TEST_DATABASE_URL=postgresql+psycopg://newsai:newsai@localhost:5432/newsai_test python -m pytest -q` | Also runs the Postgres integration test. Create the `newsai_test` database first (`docker compose exec db createdb -U newsai newsai_test`). It never uses `DATABASE_URL`. |

## Deploy on free tiers

1. **Database: Supabase.** Create a project and copy the Session pooler connection string. Change `postgresql://` to `postgresql+psycopg://` and use that as `DATABASE_URL`. Tables and the `vector` extension are created on first start.
2. **API: Render.** New Blueprint from this repo (`render.yaml`), then set the env vars. `ADMIN_PASSWORD` must be at least 12 characters: in production the API refuses to start with a weak or placeholder password. The free plan sleeps when idle, so the first request takes ~50s. That's fine for an admin tool.
3. **Admin UI: Vercel.** Import the `frontend/` folder and set `VITE_API_URL=https://<your-api>.onrender.com`. Add the Vercel URL to the API's `CORS_ORIGINS`.
4. **Cron: GitHub Actions.** Add repo secrets `DATABASE_URL`, `GEMINI_API_KEYS`, `GROQ_API_KEYS` (and optional image keys). `.github/workflows/pipeline.yml` runs hourly, and `.github/workflows/recheck-sources.yml` re-checks the Potomac24 source list every Monday. Optional `YOUTUBE_API_KEY` (YouTube Data API v3) lets NewsAI read organizations' YouTube channels; set it as a secret and on Render. Add any tuning values you changed in `.env` (models, `*_RPM`, `MAX_*`, `CLUSTER_*`, `ORIGINALITY_MAX_OVERLAP`) as repository **variables**, and the same values on Render, so the hourly worker and the API behave the same. For the admin's **Run pipeline now** button to dispatch it, set `GITHUB_TOKEN` (fine-grained, Actions: read & write) and `GITHUB_REPO` on the API.
   - Private repos get 2,000 free Action minutes per month. An hourly run of ~2–3 minutes fits; every 30 minutes may not.

## Database migrations

The schema is managed with Alembic (`backend/app/migrations`). The API and the worker apply pending migrations on start, so deploys need no manual step. A database created by an older version (before migrations existed) is detected and adopted automatically: it is marked as the baseline revision and nothing is re-created.

To change the schema:

1. Edit `backend/app/models.py`.
2. `cd backend && alembic revision --autogenerate -m "what changed"` (needs `DATABASE_URL` pointing at an up-to-date database), then review the generated file in `app/migrations/versions/`. Use `op.batch_alter_table` for column changes so the SQLite tests can run them.
3. `python -m pytest`: `test_migrations.py` fails if the migrations and the models disagree.

## Dependencies & CI

- `backend/requirements.txt` pins exact versions; the hourly worker installs it on every run, so nothing upgrades by surprise. To upgrade, bump a version, run the tests, commit. Test tools are in `requirements-dev.txt`.
- `.github/workflows/ci.yml` runs backend tests (with a throwaway Postgres) and frontend lint + typecheck + build on every push and pull request.

## Notes

- **Bot-blocking sites.** Some sites (e.g. www.npr.org pages, nytimes.com) refuse automated requests. NewsAI never impersonates a browser. It uses the feed summary as a supporting source and skips that host for the rest of the run. Prefer official RSS feeds.
- **Multiple API keys.** `GEMINI_API_KEYS` / `GROQ_API_KEYS` take several comma-separated keys. Each key is paced separately (`GEMINI_RPM`, `GROQ_RPM` per key). A key that gets a 429 rests (1 min, or 1 h for daily quota) while the next key is used; when all keys of one provider are resting, calls fall back to the other provider. Settings shows per-key usage. A Gemini key that is refused outright (403, e.g. "free tier is not available for this project") rests for an hour. Respect each provider's terms: extra accounts made only to get around free limits are not allowed. `MAX_CLUSTERS_PER_RUN` caps drafts per run.
- **Own Gemini web API last.** With `GEMINI_WEB_URL` (base URL ending in `/v1`) and `GEMINI_WEB_KEY` set, every AI task tries the official APIs first (Groq and Gemini, in the order that suits the task) and that OpenAI-style server only when they all fail; Let's chat's "auto" does the same. It is slower (15-40 s a reply) and has no real JSON mode, so replies are parsed leniently. When its key expires (401) it rests for an hour, when its Google cookies expire (503) for 10 minutes, and when it can't be reached for 5 minutes; the other providers cover in the meantime. Put the new key in `.env` and restart the API. Embeddings always use the Gemini API keys.
- **Model names** change over time. Override them in `.env` (`GEMINI_MODEL`, `GROQ_MODEL_SMART`, …) without code changes.
- **Prompts** are editable in **Settings**. Each edit is a new version, and each draft records the prompt version that wrote it.
