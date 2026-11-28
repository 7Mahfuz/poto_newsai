# Potomac24 source list and editing tools: task tracker

Status: ✅ built and tested · 👀 built, needs a look in the browser · 🔑 needs something from you

Last updated: 2026-11-28. Nothing is committed yet; the changes are in the working tree.

| # | Task | Status |
|---|------|--------|
| 0 | Source list popup on the Potomac24 news page | ✅ 👀 |
| 1 | Download the list as CSV (opens in Excel) | ✅ 👀 |
| 2 | Last scan result for each organization | ✅ 👀 |
| 3 | Capability icons in the list | ✅ 👀 |
| 4 | Edit the list in the app and import the spreadsheet | ✅ 👀 |
| 5 | Weekly automatic re-check | ✅ 👀 |
| 6 | YouTube channel feeds | ✅ 🔑 |
| 7 | AI review tools: headline ideas and quick edits | ✅ 👀 |
| 8 | Image search on the Review page | ✅ 👀 |
| 9 | Living stories: write an update to a published story | ✅ 👀 |

Checks run: backend `pytest` (127 passed, 2 skipped; 20 new tests), frontend `tsc`, `oxlint` and `vite build` all clean. Nothing has been tried in a browser yet (the only database set up locally is production).

## Before you deploy

1. **Render:** `openpyxl` is a new dependency (`backend/requirements.txt`); a redeploy installs it. No database migration is needed.
2. **GitHub:** the new workflow `.github/workflows/recheck-sources.yml` uses the `DATABASE_URL` secret that already exists.
3. 🔑 **Optional, YouTube:** create a key in Google Cloud Console → APIs & Services → enable "YouTube Data API v3" → Credentials → API key. Then set `YOUTUBE_API_KEY` on Render and as a GitHub Actions secret. Settings → Connections shows whether it's connected.

---

## 0–3. The source list popup

The **Source list (16)** button on the Potomac24 news page opens the popup.

- **Each organization** shows its number, name, status, type and note, its links, and a row of capability icons for website, own news, events, mentions, LinkedIn, Facebook and YouTube. Hover an icon to see why.
- **Last scan:** for example "12 items · scanned 2 hours ago", "1 of 2 feeds failing" or "Not scanned yet". Hover to see the errors. Each scan on the news page records this.
- **Search and status filters.** "Test or follow →" jumps to that organization's feeds on the page.
- **Download CSV** exports what's shown (respecting the search and filter). The file opens in Excel.

Files: `frontend/src/pages/Potomac24SourceList.tsx`, `frontend/src/lib/potomac24.ts`

## 4. Edit the list in the app and import the spreadsheet

The list is now kept in the database (`app_settings` key `potomac24_list`). Until someone changes it, the bundled `backend/app/data/potomac24_sources.json` is used, so nothing changes on deploy.

- **Add organization:** name, type, five links and a note. NewsAI creates starter feeds for the website (auto-detect) and for Bing News mentions, both marked "Partial" until tested.
- **Edit** (pencil): the same fields plus status. Changing the website also moves the auto-detected website feed.
- **Remove** (bin): asks first. Feeds you already follow stay on the Sources page.
- **Import spreadsheet:** upload the Potomac24 `.xlsx`. Links are read from the cells' hyperlinks. Rows are matched to existing organizations by name or website; new ones are added and links updated. Nothing is ever deleted.
- **Reset to original** appears once the list has been edited. It discards edits and imports.

API: `POST /api/sources/potomac24/orgs`, `PATCH|DELETE /api/sources/potomac24/orgs/{id}`, `POST /api/sources/potomac24/import`, `POST /api/sources/potomac24/reset`
Code: `backend/app/services/potomac24_list.py`

## 5. Weekly automatic re-check

The re-check tests every feed, records its health and updates statuses:

- **ready**: a ready-quality feed works
- **partial**: only weaker feeds work
- **blocked**: every feed failed 2 checks in a row (one bad hour isn't enough)
- "manual" organizations are never changed. The "Checked" date in the popup footer updates.

How it runs: the **Re-check now** button in the popup, and every Monday at 06:30 UTC via `.github/workflows/recheck-sources.yml` (`python -m app.worker.recheck_sources`).

## 6. YouTube channel feeds 🔑

The new source type `youtube` reads a channel's latest uploads through the YouTube Data API v3. youtube.com blocks feed readers in robots.txt, so the API is the allowed route. It costs about 2 of the free 10,000 daily quota units per read. Channel URLs like `/user/X`, `/channel/UC…`, `/@handle` and `/c/X` all work.

With `YOUTUBE_API_KEY` set, every organization with a YouTube link automatically gets a "YouTube channel" feed and its capability shows "Works". You can also add a `youtube` source by hand on the Sources page.

Code: `backend/app/services/fetch/youtube.py`

## 7. AI review tools

The new **AI editing tools** card on the Review page has:

- **Suggest headlines:** 5 options, each with a dek and an angle (key number, local, …). Click one to use it.
- **Quick edits:** Shorter, Longer, Simpler, More formal, Tighten. You see the result first (with word count) and choose **Use this text** or **Keep mine**. The prompt forbids adding facts. Using an edit re-runs the wording check and marks the fact check as needing a re-run.
- The tools are disabled, with a reason shown, while you're editing text or the article is approved or published.

The fact check already existed (Checks panel → Re-run).

The prompts `headlines` and `polish` can be edited under Settings → Prompts.
API: `POST /api/articles/{id}/headlines`, `POST /api/articles/{id}/polish`

## 8. Images for drafts

What already existed: automatic candidates from Pexels, Unsplash and Wikimedia, the first free one picked automatically, and outlet photos shown as "reference" with a copyright warning.

New: a **search box** in the Image panel. Search with your own words (for example "Baltimore harbor"); new results go to the front of the list.

API: `POST /api/articles/{id}/images/search`

## 9. Living stories

- A published story keeps collecting related articles for **7 days** after publication, instead of new articles starting a separate story. It never triggers a second automatic draft.
- The Stories page shows **"3 new articles since you published 2 days ago"** with a **Write an update** button.
- The update is a **new draft**. The AI starts from the published text, puts the newest development in the lede and adds an "*Updated: …*" line. It keeps the published photo and goes through the usual checks. The published article is not changed.
- The draft's notes say which article it updates. After approving it, replace the published version on the site.
- The prompt `update_writer` can be edited under Settings → Prompts. Stories updated in the last N hours also show up in the Stories time filter.

API: `POST /api/stories/{id}/update`

---

## Ideas for later
- Mark the old published article as "superseded" when its update is published.
- Quick edits on a selected paragraph only, not just the whole draft.
- Move the source list into its own table if it grows past a few hundred organizations.

## Not possible without extra access
- **LinkedIn**: requires a login and its terms forbid scraping. Needs LinkedIn's partner API.
- **Facebook**: requires a login. Needs the Meta Graph API with page access.
