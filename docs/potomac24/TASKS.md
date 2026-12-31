# Potomac24 source list and editing tools: task tracker

Status: ✅ built and tested · 👀 built, needs a look in the browser · 🔑 needs something from you

Last updated: 2026-11-28 (round 2 added). Nothing is committed yet; the changes are in the working tree.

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
- **Import spreadsheet:** upload the Potomac24 `.xlsx`. Links are read from the cells' hyperlinks. Rows are matched to existing organizations by name or website; new ones are added and missing links filled in. Existing links are never overwritten and nothing is ever deleted (see task 10). It also accepts the covered-companies sheet.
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

# Round 2: getting more out of the list

Starting point (2026-11-28): of the 16 organizations, 10 work, 3 are partial, 1 is blocked (AllEvents), 1 is unusable (CONNECTpreneur: spam) and 1 is a person (Tammi Thomas).

| # | Task | Status |
|---|------|--------|
| 10 | Import the 126 covered companies (second spreadsheet) as their own group | ✅ 👀 (you press Import after deploy) |
| 11 | Tighter "news about them" searches | ✅ (2 improved; the rest had no better query) |
| 12 | Newsletter inbox: read organizations' newsletters and press emails | ✅ 🔑 (needs a mailbox) |
| 13 | Press-release wires (PR Newswire, Business Wire, GlobeNewswire) | ❌ tested, not possible |
| 14 | Calendar feeds (iCal / Luma) for events | ✅ (none of the 16 offer one; useful for new event sources) |
| 15 | Clean-up: spam and blocked organizations | ✅ nothing to change · ❓ question for the Potomac24 team |

Checks run: backend `pytest` (142 passed, 2 skipped; 15 more tests this round), frontend `tsc`, `oxlint` and `vite build` all clean.

## 10. Covered companies ✅

Source: `Assets/Source/potomac24_expanded_company_outreach_database_VR_websites.xlsx`. It lists 126 companies Potomac24 has already written about.

**To use it:** after deploying, open the Source list popup → **Import spreadsheet** → choose that file. A dry run on the real file adds **119 companies** (110 with a website). The other 7 rows are already on the list or are repeats within the sheet.

How it works:
- The import recognises this sheet by its "Potomac24 coverage link" column. It reads the company name, the verified website ("Accurate website …") and the Potomac24 story link. LinkedIn *search* links are ignored, because they aren't company pages.
- The companies form their own list, **"Covered companies"**:
  - The news page gets a second tab with the same name. It only scans when you open it, because about 230 feeds take a few minutes (requests to Bing are spaced 1.5 seconds apart).
  - The popup gets a list filter (Both / Potomac24 list / Covered companies), each company shows an **"Our story"** link to the Potomac24 article, and the CSV gets "List" and "Potomac24 story" columns.
  - The setup section ("Behind the scenes") switches between the two lists.
- Each company gets starter feeds: its website (auto-detect) and Bing News mentions, both "Partial" until tested. The weekly re-check sorts out which ones actually work.
- **Safety rules, found while testing on the real files:**
  - **An import never overwrites existing links; it only fills in missing ones.** Re-importing the original sheet would otherwise have replaced hand-corrected links in 8 organizations.
  - **Names that only differ by a suffix are treated as the same organization.** For example, "Montgomery County Economic Development Corporation-Maryland" matches "…Corporation"; without this, it was added twice. Only long names count, so "Unlock" never matches "Unlock Health".
  - A company that's already on the main list (TEDCO, bwtech@UMBC, CONNECTpreneur) stays there.
  - Scanning an empty list scans nothing. Before this fix, it scanned everything.

## 11. Tighter searches ✅

Every query was tested against live Bing News results first:

| Organization | Before | After | Result |
|---|---|---|---|
| Tammi Thomas | `"Tammi Thomas" Maryland`: unconfirmed name matches | `"Tammi Thomas" TEDCO` | **She is TEDCO's President.** All results are about her. Status Manual → Ready. |
| Innovation Maryland | generic "Maryland innovation" news | added `"Innovation Maryland, Inc"` | Fewer, more precise results. Still Partial. |
| Maryland Economic Development Corporation | `"Maryland Economic Development Corporation"` | unchanged | Results are mostly relevant; `"MEDCO" Maryland` found only 1 item. |
| Visit Baltimore | `"Visit Baltimore"` | unchanged | Nothing better: `"Visit Baltimore" president` found 2 unrelated items, `… announces` found none. |

Learned along the way:
- **Bing News RSS ignores `OR` and brackets** (every such query returned 0 items). Queries must be one exact phrase plus plain words.
- **Google News RSS** returned far more relevant results (100 for TEDCO, 58 for UMBC research). But its **robots.txt disallows our crawler**, and NewsAI respects robots.txt, so it isn't used.

## 12. Newsletter inbox ✅ 🔑

New source type `newsletter`: emails in a dedicated mailbox, read over IMAP.

- **Read-only:** nothing is marked as read or deleted. It reads the last 30 days, and one mailbox read is shared by every organization's feed (cached for 5 minutes).
- Each organization has a new **"Newsletter sender"** field in the popup's Add/Edit form, for example `tedcomd.com` or `news@tedco.md`. Subdomains count, so `tedcomd.com` also matches `mail.tedcomd.com`.
- With the inbox set up, every organization that has a sender gets a "Newsletter emails" feed, which you can scan, test and follow like any other.
- Each email becomes one item:
  - **Headline:** the subject.
  - **Link:** the organization's own article link from the email (skipping Home, Unsubscribe and the like).
  - **Image:** the main image (skipping tracking pixels and logos).
  - **Text:** the email text travels with the item, so the AI can write the story even when the linked page blocks us.

🔑 **You need to:**
1. Create a mailbox (for example news@potomac24.com, or a Gmail account with an App Password).
2. Subscribe it to the newsletters and media lists of TEDCO, UMBC, the Pava Center, Visit Baltimore, the Department of Commerce and the others.
3. Set `NEWSLETTER_IMAP_HOST`, `NEWSLETTER_IMAP_USER` and `NEWSLETTER_IMAP_PASSWORD` (optionally `_PORT` and `_FOLDER`) on Render and as GitHub Actions secrets.
4. Fill in each organization's "Newsletter sender" in the popup. Settings → Connections shows whether the inbox is connected.

Code: `backend/app/services/fetch/newsletter.py`

## 13. Press-release wires ❌

All three were tested live:
- **GlobeNewswire** refuses us (HTTP 403), including its keyword feeds.
- **PR Newswire** only has a firehose of every release (crypto, law firms, …), with no per-organization feed.
- **Business Wire's** public feed had 2 items, and there's no per-organization filter.

There's nothing to add. Wire releases about these organizations still arrive through Bing News mentions, which index the wires.

## 14. Calendar feeds ✅

New source type `calendar` reads iCalendar (.ics) feeds: Luma calendars, Google Calendar public links, WordPress "The Events Calendar" (`/events/?ical=1`) and the "subscribe" links of most event platforms.

- It returns upcoming events, soonest first, and drops past and cancelled ones.
- Times use the event's own time zone (Eastern if none is given), and all-day events show as their date.
- The link comes from the event's URL or its description.
- Optional region filter: set `regions` to "MD,DC", for example.

**Tested on our 16 organizations: none publish a calendar file.** Three return normal pages, Baltimore Fishbowl returns 404, and bwtech and TEDCO block us. So this is for adding *new* event sources (Luma groups for MD, VA, PA and DC tech, for example) on the Sources page. I don't have verified Luma calendar addresses; add the ones the Potomac24 team follows.

Code: `backend/app/services/fetch/calendar.py`

## 15. Clean-up ✅

- **CONNECTpreneur** is already "Not usable" with no feeds, so it adds nothing to scans. It stays on the list in case its site is cleaned up.
- **AllEvents** is already "Blocked" with no feeds; Eventbrite covers the same events.
- ❓ **For the Potomac24 team:** which organizations matter most? Are there others they follow (newsletters they already get, Luma groups) that should be added?

---

# Round 3

| # | Task | Status |
|---|------|--------|
| 16 | Export a drafted (AI-generated) article as PDF | ✅ 👀 |
| 17 | Record & transcribe page: record, transcribe, polish, AI edits, master corrections, save | ✅ 👀 |
| 18 | Editorial workspace: chat per event, attachments, long audio/video, speakers, quotes, articles and revisions | ✅ 🔑 |
| 19 | Recordings inbox: Google Drive folder, email folder, API keys for apps | ✅ 🔑 |

## 16. PDF export

The new **PDF** button on the Review page sits next to Copy Markdown and JSON, under the Approve/Reject panel. It downloads the article as a Letter-size PDF:
- **Top:** category, status and date, then the headline, dek and photo with its credit (a tall photo is capped so it doesn't fill the page).
- **Body:** the story text with subheads, bullets, quotes, bold and italic.
- **End:** the sources, as clickable links.
- **Every page:** a footer with the status ("DRAFT - not reviewed", "APPROVED", …), the article number, the export time and the page number, so a printed draft can't be mistaken for a published story.

It uses the last saved text; unsaved edits aren't included. Typographic quotes and dashes become plain ones, and accented Latin letters (é, ñ) work. Other scripts (Chinese, Arabic) show as "?", because the PDF uses built-in fonts so no font files need to be shipped.

API: `GET /api/articles/{id}/export?format=pdf`. New dependency: `fpdf2==2.8.3`. Code: `backend/app/services/pdf_export.py`

## 17. Record & transcribe

A new page, **Record & transcribe** (`/record`), sits under From transcript in the menu.
- **Record** from the microphone, with pause, resume and a level meter, or **upload audio** (MP3, M4A, WAV, WebM, OGG or FLAC, up to 19 MB each). Recordings are cut into 5-minute parts, and each part is transcribed as soon as it ends, so the text appears during the meeting and there is no length limit. A part that fails holds the parts after it so the text stays in order. You can retry it, skip it, or listen to and download its audio.
- The recording keeps going if you open another page. A red dot on the menu item shows it's live, and the text is added when you come back. Closing the tab asks first.
- **Polish** fixes punctuation and misheard words, removes filler words (um, uh), and splits the text into paragraphs, one 10,000-character part at a time. If the AI returns a part much shorter than the original, the original is kept.
- **Ask the AI to change it** takes any instruction in your own words: label speakers, Q&A format, remove small talk, translate, add a summary. There are one-click ideas too. Every AI change can be undone and redone.
- **Master corrections** is a shared list of misheard words and their house spelling ("Ted Co" → "TEDCO"). It is sent to speech recognition as spelling hints, given to the AI in every polish and edit, and applied word for word to every result. To add one, select the word in the transcript and press **Fix a word**; it is also fixed in the open transcript.
- **Save**, **Save & new**, and the **Saved transcripts** list (open, search, delete). Only the text is saved; audio stays in the browser and can be downloaded.
- **Write a story** opens From transcript with the text filled in.
- Speech to text uses Groq Whisper (`GROQ_WHISPER_MODEL`, default `whisper-large-v3-turbo`), with Gemini as the fallback, both from the existing key pools. The polish and edit prompts (`transcript_polish`, `transcript_revise`) can be edited in Settings.

API: `/api/recordings` (list, get, create, update, delete), `/api/recordings/transcribe`, `/polish`, `/revise`, `/corrections` (GET/PUT), `/corrections/apply`. New table `recordings` (migration `0005_recordings`). Code: `backend/app/services/recordings.py`, `backend/app/services/llm/speech.py`, `frontend/src/pages/RecordTranscribe.tsx`, `frontend/src/lib/recorder.ts`.

## 18–19. Editorial workspace and recordings inbox

Built on 7 December 2026 from the client's request. The full description, the free-service limits and the deploy steps are in [EDITORIAL_WORKSPACE.md](EDITORIAL_WORKSPACE.md) under "What is built".

Checks: 256 backend tests and 24 frontend tests pass; `tsc`, `oxlint` and `vite build` are clean. It was also run end to end in a browser on a local copy with the real free AI keys.

🔑 Before deploying:
- On Render, set `GEMINI_MODEL=gemini-3.8-flash` (or delete the setting so the new default is used).
- Migration `0008_workspace` was run on the live database on 7 Dec 2026.
- The Drive folder and the email folder are optional. When one is set up, the API checks it every hour by itself (no GitHub Actions).

API: `/api/workspaces/...`, `/api/inbox/...`, and the public `/api/ingest/recordings` (needs an API key). New tables (migration `0008_workspace`): `workspaces`, `workspace_items`, `workspace_messages`, `ingest_tokens`, `inbox_recordings`.

Code:
- `backend/app/services/workspace.py`, `inbox.py`, `documents.py`, `llm/vision.py`
- `frontend/src/pages/Workspace.tsx`, `frontend/src/pages/workspace/`
- `frontend/src/lib/mediaQueue.ts`, which cuts media in the browser with `mediabunny`

---

# Round 4: Intelligence (8 December 2026)

A new **Intelligence** group in the sidebar. Nothing is committed yet.

| # | Task | Status |
|---|------|--------|
| 20 | Scoop Radar: new SEC Form D filings and SBIR/STTR awards in MD, VA and DC | ✅ 👀 |
| 21 | Ecosystem Map: who funds, leads and runs what, plus "Ask the ecosystem" | ✅ 👀 |
| 22 | Live Event Desk: record an event, get quotes and key moments as it happens | ✅ 👀 |
| 23 | One-click social pack: LinkedIn, X, newsletter and Instagram slides from a draft | ✅ 👀 |

Checks: 284 backend tests pass (17 new); `tsc`, `oxlint` and `vite build` are clean. All four were run end to end on a local copy (scratch SQLite) with the real free AI keys and real SEC, USAspending and Potomac24 data. The pages have not yet been tried in a browser.

🔑 Before deploying:
- Migration `0009_radar_map_social` runs on deploy (new tables `signals`, `entities`, `entity_aliases`, `entity_links`, `entity_mentions`, `graph_sources`, and a `social_pack` column on articles).
- The five new prompts (`scoop_writer`, `social_pack`, `graph_extract`, `ecosystem_ask`, `live_moments`) are added automatically and can be edited in Settings.
- The radar checks by itself every 3 hours. Set `RADAR_AUTO_CHECK=false` on Render to turn that off.
- Recommended: set `BOT_CONTACT` to a newsroom email. The SEC asks automated readers to say who they are.

## 20. Scoop Radar
- Reads SEC EDGAR Form D filings (companies and funds raising money) and SBIR/STTR awards from USAspending for the states you choose. The SBIR.gov API blocks automated readers, so it is not used.
- Each record shows the company, the amount, the date and its people. Companies Potomac24 already covers or has written about are marked.
- Real-estate deals are hidden by default. Funds can be filtered.
- Tick one record, or up to 6 for a roundup, and press **Write story**. The writer only says "raised" for money already sold, and names the filing as its source.
- Tested: 44 real records in 10 days. A story on a $124.5M raise passed the fact check.

## 21. Ecosystem Map
- Builds a network of companies, people, investors, programs and agencies from the radar, the Funding and Pitch listings, workspaces and Potomac24 stories. **Read more stories** sends the next batch to the AI, newest first, and each story is read only once.
- Click a dot to see its connections and its timeline. You can rename, merge duplicates (the old name keeps working) or hide a dot.
- **Ask the ecosystem** answers in plain language and cites the records it used.
- Tested: 8 real stories read in under 3 minutes, making 210 entities and 210 links. "What has TEDCO funded recently?" correctly answered Neurava ($500,000) and named its CEO and COO.

## 22. Live Event Desk
- Records in the browser in 45-second parts. Each part is transcribed and checked for quotes, numbers, announcements and claims.
- Quotes are checked word for word against the transcript. Star the moments you want, then **Write story** uses them.
- **Practice run** feeds a pasted transcript in, so it can be tried without a live event.
- Tested: a practice event became a draft. The fact check flagged 2 lines the writer added that the transcript does not support. The editor sees these in Review as usual.

## 23. Social pack
- On the Review page: LinkedIn post, 3 X posts (each fits 280 characters with the link), a newsletter blurb and Instagram slides (1080×1350 PNG, Potomac24 colors). All the text can be edited.
- Takes about 2 minutes. Quote cards are only kept when the quote is in the article.

Code: `backend/app/services/radar.py`, `ecosystem.py`, `live.py`, `social.py`, `fetch/edgar.py`, `fetch/usaspending.py`; `frontend/src/pages/Radar.tsx`, `Ecosystem.tsx`, `LiveDesk.tsx`, `components/ForceGraph.tsx`, `components/SocialPack.tsx`, `lib/liveRecorder.ts`.

## 24. Source photos, credits and AI image remake (2026-12-08)
- A new draft shows the source outlet's own photo by default, credited by name ("Photo: The Banner", with a link to the story). The editor's own upload still comes first.
- Review shows **Rights not confirmed** on that photo and asks "Do we have the right to publish this photo?" **We have rights** records who confirmed it. Without it, Approve and Publish list it as a warning to override.
- Every image in the picker shows whose it is. A caution mark means another outlet's photo with rights not confirmed.
- **Remake with AI**: describe a change ("remove the logo", "turn it into an illustration"). Uses free Cloudflare Workers AI (FLUX.2 klein 4B, about 80 edits a day, 5-60 seconds each). Needs `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN`. The remake is saved with the uploads and keeps the original's credit. A remake of an outlet's photo still needs rights confirmed.
- Not yet tried against the real Cloudflare API (no key set). The request follows Cloudflare's FLUX.2 multipart pattern (`prompt`, `input_image_0`, `width`, `height`); tested with mocks.

Code: `backend/app/services/image_edit.py`, `images.py`, `editorial.py` (IMAGE_RIGHTS), `api/articles.py` (`/images/remake`); `frontend/src/pages/Review.tsx` (`HeroImage`, `ImagePicker`, `RemakeImage`).

---


## 25. Daily desk: the Potomac24 list, written automatically every hour (2026-12-09) ✅ 👀

The hourly check now reads only the **main Potomac24 list** (14 organizations with feeds, not the covered
companies). The free public sources are **paused**: the Sources and Stories pages stay in the menu with a notice,
and a switch in Settings ("Also read the free public sources") turns them back on. Every manual button stays.

Each hour, for every new item on the list:
1. It is sorted into **News, Events or Funding** (event date → Events; money words → Funding; the AI can move a
   news item after reading it). The same headline from two feeds (own site + Bing mentions) is kept once.
2. **Fresh items are written automatically**: news published in the last 36 hours, or an event in the next 60
   days. Up to 6 drafts per run; the rest follow at the next run. Older or undated items are kept as
   "Not written automatically" with a **Write draft** button.
3. The draft is filed under **potomac24.com categories** (read live from the site; a saved copy and a built-in
   snapshot are the fallback). Up to 3, the first is the main one.
4. **Pictures:** the source's own photo stays the default (with the rights check), and an **AI picture**
   (Cloudflare FLUX.1 schnell, free) is added next to it. If the source had no photo, the AI picture is used.

New **Daily desk** page (sidebar, under Dashboard): day picker (today plus the last 14 days, or any date),
News / Events / Funding tabs, groups Ready for review → Being written → Reviewed → Not written automatically,
section dropdown on every item, dismiss / bring back, "Check now".

Review page: **Filed under** category chips + dropdown; Image panel gains **Upload a photo** (with credit) and
**New AI picture** (from a description); Remake with AI is unchanged.

Checked: backend `pytest` 321 passed (18 new in `tests/test_daily_desk.py`), frontend `tsc`, `oxlint`, `vite build`
clean. Real run on a scratch SQLite DB with the real list and keys: 142 items found, 32 queued, 97 older, 13
duplicates; 2 drafts written with categories and an AI picture. Not yet viewed in a browser.

**Before deploying:**
- Migration `0010_daily_desk` (new `desk_items` table, `generated_articles.p24_categories`) runs on start.
- GitHub → Settings → Secrets: add `CLOUDFLARE_ACCOUNT_ID` + `CLOUDFLARE_API_TOKEN` (or `CLOUDFLARE_ACCOUNTS`) so
  the hourly Action can make AI pictures. Variables: `PUBLIC_API_URL=https://poto-newsai.onrender.com` (the AI
  pictures the Action makes are served by the API).
- Optional tuning (Action variables and Render): `DESK_MAX_DRAFTS_PER_RUN` (6), `DESK_LOOKBACK_HOURS` (36).
- Storage: each AI picture is saved in the database at about 150-180 KB.

Code: `backend/app/services/daily_desk.py`, `p24_categories.py`, `image_edit.generate`, `backend/app/api/desk.py`,
`frontend/src/pages/DailyDesk.tsx`, `components/FreeSources.tsx`.

## 26. Review queue by day, saved news lists, no paying twice, AI picture remade from the source photo (2026-12-09)

- **Review queue opens on today** (Eastern time, like the Daily desk): a "Written" row with **Today**, **from** and
  **to** dates. Tab and topic counts follow the dates. Earlier dates show a **Fetch news** button and load only when
  pressed (the drafts come from the database; nothing is written again). The choice stays in the URL, so coming back
  from a draft keeps it. The menu badge still counts every draft.
- **Saved news lists**: a scan (Potomac24 list, covered companies, your sources, free feeds) is saved in the database
  (`app_settings` `scan:*`). Opening the page shows the saved list at once ("saved list · fetched 2 h ago"); feeds are
  read again only with **Fetch news again**. A list never fetched is fetched on first open. A scan of only some
  organizations doesn't replace the saved list.
- **No second draft for the same news**: headlines that already have a draft show **Draft written** and an **Open the
  draft** button. Writing the same article(s) again stops with "Already written": **Open the draft** (no AI cost) or
  **Write again** (`force`). Pressing Write twice while a draft is being written doesn't start a second one.
- **AI picture = the source photo, remade**: the automatic AI picture now sends the outlet's photo to FLUX.2 klein
  with "re-create as a new editorial photograph of the same subject and setting: new angle and lighting, no text or
  logos, no recognizable faces". It keeps the outlet's credit ("AI-edited image · based on a photo by …") and the
  rights check. With no source photo (or one that can't be downloaded) it falls back to drawing from the description
  as before. Tried once with the real API: 8 seconds, same scene and look, new shot.

Checked: backend `pytest` (5 new in `tests/test_saved_news.py`, desk image tests updated), frontend `tsc`, `oxlint`,
`vite build`. Real scan on a scratch SQLite DB: fetch 39 s (117 items, 25 events), reopening the saved list 0.02 s.
Not yet viewed in a browser.

Code: `backend/app/services/scan_store.py`, `api/sources.py` (GET `/potomac24/scan`, GET `/scan`), `api/stories.py`
(compose-picked 409), `api/articles.py` (`date_from`/`date_to`), `services/daily_desk.py` (`auto_picture`,
`remake_candidate`), `services/image_edit.py` (`recreate`); `frontend/src/pages/Queue.tsx`, `components/NewsScan.tsx`.

## 27. Review queue: delete a draft, Refresh news for the chosen days (2026-12-09)

- **Delete** (bin icon on every draft card, asks first). The news stays on the Daily desk to be written again.
- **Refresh news** (Review queue header) for the dates picked (today by default), two choices:
  - **Just new ones**: reads the Potomac24 list again and writes drafts only for that period's news without a draft.
  - **Full refresh**: also deletes that period's drafts still in review and writes them again. Approved, published
    and rejected stories are kept.
  News counts for a day by its **publish date** (Eastern); undated items stay on the Daily desk (an old page found
  today would otherwise look like today's news). Up to 30 drafts per refresh; the rest wait for the next one.
  Runs in the background (`POST/GET /api/desk/refresh`), one at a time; a strip shows progress, the drafts show
  under Being written.
- Dry run on the real list (AI stubbed): yesterday had 11 dated items, 11 drafts queued; a second run queued none.

Code: `daily_desk.run_refresh`, `api/desk.py`, `tests/test_refresh.py`; `frontend/src/components/RefreshNews.tsx`,
`pages/Queue.tsx`.

## 28. Review queue: Get social posts (LinkedIn and Facebook through Apify) (2026-12-09) 🔑

- **Get social posts** (Review queue header, asks first) reads posts published **today** (Eastern) on the list's
  LinkedIn pages (13; the Connectpreneur LinkedIn *group* is skipped, its posts aren't public) and Facebook
  pages (8) through Apify store actors: `harvestapi~linkedin-company-posts` (`postedLimitDate`) and
  `apify~facebook-posts-scraper` (`onlyPostsNewerThan`). The date filter runs at Apify, so only today's posts
  are paid for; `maxTotalChargeUsd` (APIFY_MAX_CHARGE_USD, default $0.50) caps one run.
- **One story, not two**: a post whose link, or whose opening matches the headline of an item the desk already
  has (same organization, last 3 days), is added to that item as a source. Otherwise it becomes a desk item.
- **Drafts** are written from the post's linked article (when readable) plus the post. LinkedIn's short links
  (lnkd.in) are not followed: LinkedIn's robots.txt forbids automated access, and the app honours robots.txt.
  Facebook's actor returns real link addresses. Short posts with no readable link wait on the Daily desk.
- Posts already read are skipped, so pressing it again later in the day only picks up new posts. One run at a
  time (`POST/GET /api/desk/social`); a strip shows progress, the result and this month's Apify usage.
- **Where it came from**: drafts from a post carry a "LinkedIn post" / "Facebook post" / "Instagram post" chip
  (brand-coloured mark) on the Review queue card and Daily desk card, the mark before the Daily desk row title, and on
  the Review page a chip in the header that opens the original post, plus the mark on that source's card.
- **Several tokens**: `APIFY_TOKEN` takes a comma-separated list. Each press asks Apify about every token first and
  uses the one with the most credit left; a token refused (expired/revoked) or out of credit mid-run hands over to
  the next. **Settings > Apify tokens** checks them live (`GET /api/settings/apify`): working / credit used up /
  expired or revoked, account name, $ used of the month's limit and reset date. Tokens are never sent to the page.
- **Choice per press**: LinkedIn on, Facebook off by default. Real run 2026-12-09: LinkedIn ~1.4¢ a press, Facebook
  ~5.7¢ (its actor charges for every page, even with no posts today). Drafts from a post alone are short briefs
  (writer note: nothing beyond the post's words); the first real draft without it had an invented quote.
- Needs `APIFY_TOKEN` (one free account; Apify's terms forbid several). Without it the button explains why it's off.
- Not yet run against the real Apify (no token): tested with faked Apify answers.
- Scraping breaks LinkedIn's and Meta's terms even through Apify: the owner's decision.

Code: `services/social_posts.py`, `daily_desk.write_item`, `api/desk.py`, `tests/test_social_posts.py`;
`frontend/src/components/SocialPosts.tsx`, `pages/Queue.tsx`.

## 29. Stories from Funding, Pitch competitions and Events; type badges; dates and links on every draft (2026-12-10)

- **Stories from the cards, automatically**: the hourly run has a third step, **Funding · Pitch · Events**. Every
  approved Funding / Pitch competition / Events card that is still open and has no story yet gets a news draft
  (up to 3 a run, soonest deadline or event first), with an AI picture like a Daily desk draft. Each card is written
  **once**: deleting the draft doesn't bring it back next hour (`app_settings` `cards_auto_written`). Cards still
  waiting for approval are never written. The **Write story** / **Write roundup** buttons on the card pages stay.
- **Type badges** on every draft: **News**, **Event**, **Funding**, **Pitch competition** (Review queue card, Review
  page header, Daily desk card and rows). The Review queue has a type filter row with counts. On the Review page the
  type is a dropdown, so the editor can correct it. Set when the draft is written: Daily desk section (pitch
  competitions by their words or the "Pitch Competitions" category), the cards' kind, or guessed from the headline.
- **Dates and links**:
  - Review queue card: the deadline / event day ("Apply by Dec 31", "Pitch day Jan 14, 6:00 PM", soon = orange,
    passed = red), **Apply** / **Register** buttons, and the number of links.
  - Review page, new **Dates & links** panel above the sources: key dates with "in N days", Apply / Register / Official
    page buttons, every source page with its outlet and exact publish date, and **All links in the sources** (every link
    in the article text). Each source card shows its exact publish date instead of "2 days ago".
  - Links are read when a page is stored (apply / register links from the whole page; other links only from the
    article text, not menus, footers or share buttons). Drafts written before today have none: **Find links** on the
    Review page reads their source pages again (no AI).

Checked: backend `pytest` 384 passed (11 new in `tests/test_story_type_links.py`), frontend `tsc`, `oxlint`, `vite build`.
On scratch SQLite copies: migration 0011 ran on a 0010 and a 0006 database; Find links on two real Baltimore Fishbowl
drafts found the article links and a ticket link (Register); the hourly card step wrote 3 real drafts (funding, pitch,
event) in 78 s with the right type, dates and links, a second run wrote none; AI picture added with the real Cloudflare
key. Not yet viewed in a browser.

**Before deploying:** migration `0011_story_type_links` (`raw_articles.links`, `generated_articles.story_type`, existing
drafts get a type) runs on start. Approved, still-open cards already on the live site will be written up 3 per hour.

Code: `services/links.py`, `story_type.py`, `draft_info.py`, `opportunity_story.step_cards`, `api/articles.py`
(`story_type` filter, `type_counts`, `POST /{id}/links`); `frontend/src/components/StoryType.tsx`, `lib/storyTypes.ts`,
`pages/Queue.tsx`, `pages/Review.tsx` (`DatesAndLinks`), `pages/DailyDesk.tsx`.

## 30. Social posts: double checks before merging, and finding the post's story on the web (2026-12-11)

Draft 126 joined the Pava Center's Dec 10 LinkedIn gift-guide post to a July 3 WBAL article about student
entrepreneurship, so the draft led with five-month-old news and the LinkedIn source showed WBAL's headline.

**Guards when a post is matched to website news** (`social_posts.same_story`, `find_match`, `match_post_item`):
- The organization's own name no longer counts as matching words ("Johns Hopkins' Pava Marie LaPere Center" in
  a headline matched 7 of 11 words of any Pava Center post).
- Post and page must be published within 3 days of each other (`close_in_time`, `SAME_STORY_DAYS`); undated
  ones are still matched by headline. A post linking the exact page still merges.

**Double checks before a draft is written from a post and a page** (`check_page`):
- A page matched by headline (website news joined to a post, a post merged into website news, a web find) must
  be from the same days and contain at least 45% of the post's opening words, not counting the organization's
  name (`relates`; unrelated pages score ~0.25, the same story ~0.7).
- Then an AI reader (`ai_same_story`, router task `same_story`, fast tier) says whether they report the same
  news; "no" refuses even a page the post links to. When no AI answers, the word checks decide.
- A refused page (or post) is left out of the draft. The Review page's Checks card has a **Source check** box
  listing what was left out and why (`fact_check.source_check`, kept when checks are re-run).

**A match is merged; nothing is lost silently:**
- A post that matches a story is merged into it, also when that story's draft is already written: the post is
  added to the draft's sources (Rewrite draft uses it) and the Review page's Source check says "New source after
  this draft was written" (`add_to_draft`, `fact_check.source_check.added_later`). The text isn't rewritten on its
  own, since the editor may have edited it. Website news found after a post's draft was written is read, checked
  and added to that draft the same way (`join_page_to_written_post`); if it fails, it stays its own story.
- Before merging a post into a story whose page is stored (always so once written), the double checks run
  against that page; a post failing them stays its own story.
- A merged post or joined website page that the checks refuse when the draft is written is released: it is taken
  off the story and queued as its own story for the next hourly run (`release`; "Kept on the Daily desk as its own
  story" on the Review page). Before, it stayed a "duplicate" nobody wrote.
- A post from an author who isn't on the list is merged only by an exact link, never by headline.

**Own Gemini web API last** (owner's choice): every AI task, and Let's chat's "auto", now tries Groq / Gemini first
and the Gemini web API only when they fail. It had been first and often took 45 s or more (timeout 180 s) per call.

**Links:**
- Bare home pages are not article links (`is_article_link`): LinkedIn turns words like "Technical.ly" and
  "Mo.Na. Gems" into links (`http://Technical.ly`, `http://Mo.Na`).
- LinkedIn short links (lnkd.in) are still not followed (LinkedIn's robots.txt). Apify returns only the short
  link, never the real address.
- **Finding the post's story on the web**: a post with no readable link is looked up on Bing News by its headline
  (`search_query`, `web_candidates`, `desk_web_search` setting, on). A result counts only when it is published
  within 3 days of the post, isn't a social site, and its headline words are in the post; it then goes through
  the double checks. A site that blocks the app (technical.ly, pavacenter.jhu.edu) can't be used as a source,
  but its link is shown on the Review page.
- News mentions are credited to the outlet that published them (wbaltv.com), not the organization they mention.

Checked: backend `pytest` all passed (9 new tests in `tests/test_social_posts.py`; tests never reach Bing or an
AI: `conftest._no_live_story_checks`); frontend `tsc`, `oxlint`. On 28 real LinkedIn posts (Dec 9–11 Apify runs,
live Bing): the finder found the original story for 4 posts and no wrong one (it skipped a Dec 2025 JHU "holiday
gift drive" for the gift-guide post); all 4 were on technical.ly, which blocks the app.

## 31. Apply / register / donate / volunteer / take-part links in the story itself (2026-12-11)

Links were found (#29) but only shown as buttons on the Review page: the writer gets fact sheets, never links,
so stories never told readers where to apply, register or give. Donate, volunteer and survey links weren't
recognised at all, and LinkedIn / Facebook post sources kept no links.

- **"How to get involved" box** at the end of every new draft: a highlighted block quote with one line per link
  (**Apply**, **Register**, **Donate**, **Volunteer**, **Take part**), up to 6. Added after the originality and fact
  checks, so its link texts never count as copied wording or claims. Regenerate rebuilds it; Polish keeps it
  word for word; the editor can edit or delete it in the text. The writer is told what readers can do and asked
  to say so in the story, without writing addresses (the box has them).
- **New link kinds**: donate (donate, give now, sponsor; GoFundMe, Givebutter, Donorbox, Classy, Zeffy…),
  volunteer (SignUpGenius, VolunteerMatch…), participate (take the survey, sign the petition, vote for, submit
  comments; SurveyMonkey, Qualtrics, change.org…). A story's slug is not an action (`/survey-finds-…`).
- **Fewer wrong links**: links in a site's menus, page header and footer are never action links; donate /
  volunteer / take-part links in sidebars neither (that is where an outlet asks support for itself); login,
  newsletter and "support our journalism" links are skipped. A platform's own links aren't tickets (every link
  on eventbrite.com contains "eventbrite."). A button found outside the article goes in the box only when the
  source's text speaks of that action, and not when the page has more than 2 of that kind (a listing page:
  CONNECTpreneur's home page lists 7 events' Register buttons).
- **Social posts**: each address's kind comes from the words around it in the post ("Donate here 👉 https://…");
  LinkedIn's lnkd.in short links are included (readers can open them; the app still doesn't follow them).
- **Older drafts**: Review page → Dates & links → **Add links to story** (or **Update link box**). Reads source pages
  never read for links and the links in older post sources' text first; no AI.

Checked: backend `pytest` 417 passed (12 new in `tests/test_action_links.py`), frontend `tsc -b`, `oxlint`. Live
read-only check (no database): Baltimore Fishbowl's own Donate / Support buttons are not picked up; MD Tech
Council's "Learn More" → `/Events/Register/…` is Register; eventbrite.com's own menus give nothing. No real
draft was written; not yet viewed in a browser. No migration.

Code: `services/links.py` (`action_kind`, `page_action_links`, `text_links`, `story_action_links`, `with_action_box`),
`writer.py` (`_action_instruction`, box in `generate_from_sources`, `polish_body`), `social_posts.post_link_list`,
`draft_info.post_links_from_text`, `api/articles.py` (`POST /{id}/action-box`); `frontend/src/pages/Review.tsx`
(`DatesAndLinks`), `components/StoryType.tsx`, `lib/storyTypes.ts`, `lib/types.ts`, `lib/api.ts`.

## 32. Stories that hit an AI rate limit wait and start again by themselves (2026-12-11)
Before, a story the AI couldn't write because every provider was rate-limited showed up under "Being written" as
failed with a Try again button. Now it doesn't fail. It goes **waiting**, with an hourglass and a countdown:
- It starts again by itself once **no other story is being written** and at least one AI key has cooled down.
  Two start at a time, oldest first. If the AI is still busy, it waits again, a little longer each time
  (2, 4, 8, 15, then every 30 minutes). After 24 waits (about ten hours) it gives up and shows Try again.
- **Start now** skips the timer. **X** asks first, then stops waiting and removes it. A Daily desk item goes back to
  the desk with Write draft.
- A waiting job lives in the database, so it carries on after a restart (queued and running jobs are still marked
  interrupted). The hourly Daily desk run leaves an item alone while its job is waiting, so nothing is written twice.
- When nothing is being written, the header shows "N stories waiting for AI".

Also: a queued job is now marked lost only after 12 hours, not 20 minutes, because a big Refresh news queues dozens
of stories behind two workers. A running job is still marked lost after 20 minutes from when it started.

Migration `0012_draft_job_ai_wait` adds `draft_jobs.retry_at` and `draft_jobs.ai_waits`.

Code: `services/draft_jobs.py` (`is_ai_busy`, `_wait_for_ai`, `resume_waiting`, `start_resumer`, `start_now`,
`cancel_waiting`), `daily_desk._due`, `scan_store.ACTIVE`, `api/stories.py` (retry = Start now, dismiss = stop
waiting), `main.py`; `frontend/src/components/DraftJobs.tsx`, `lib/draftJobs.ts` (`isWriting`, `isWaiting`).

## 33. General News: regional news websites beside Potomac24; source-date sorting; menu renames (2026-12-12)
- **Menu:** Review queue → **Potomac24 News Review**, Daily desk → **Potomac24 Daily Desk**, plus **General News
  Review** (`/general`) and **General Daily Desk** (`/general/desk`). Each review page has its own badge count.
- **General News:** 40 free regional news websites (DC 8, MD 11, VA 12, PA 9) in `data/general_news_sources.json`.
  Each feed was checked with our own fetcher (robots.txt respected), and one article page per outlet was read in full.
  Sites that refuse our requests were left out (Maryland Matters, Virginia Mercury, Capital-Star, Cardinal News,
  bizjournals, Technical.ly, among others), as were paywalled ones.
- **Hourly run:** after the Potomac24 steps, `general_scan` then `general_write`. Up to 10 drafts per run, only from
  the last 12 hours; older stories stay on the General Daily Desk with Write draft. If the AI was rate-limited during
  the Potomac24 write, the General write waits for the next run. Wire round-ups (e.g. the Inquirer's
  "AP Top News at …", `/wires/`) are dropped. Refresh news works on both review pages (General: up to 15 drafts).
- **State pills** (DC / MD / VA / PA) on General News Review and the General Daily Desk; the state is shown on cards.
- **Sort:** both review pages open on **Newest source** (the newest source article's publish date). **Newest written**
  is one click away.
- **Fix:** Gemini calls now time out after 4 minutes (`GEMINI_TIMEOUT`). Without a limit, a hung request had stalled
  a write for over 30 minutes.

Migration `0013_general_news` adds `stream` and `region` to `desk_items` and `generated_articles`. Existing rows
become `p24`.

Checked locally on scratch SQLite: a real scan found 629 stories from all 40 sites in 26 s (one site timed out once).
One real General draft was written end to end in about 4 minutes: DC, filed "Virginia News", AI picture added.
Backend `pytest` 429 passed; frontend `tsc -b` and `oxlint` are clean.

Code: `services/general_news.py`, `daily_desk.py` (`collect(stream=…)`, `step_scan_general`, `step_write(stream=…)`,
`_expire_general`, refresh per stream), `pipeline.py`, `api/desk.py`, `api/articles.py` (`stream`, `region`, `sort`,
`region_counts`), `llm/gemini.py`; `frontend/src/pages/Queue.tsx` and `DailyDesk.tsx` (`stream` prop),
`components/RefreshNews.tsx`, `Layout.tsx`, `PipelineStepper.tsx`, `App.tsx`.

## 34. Full refresh clears the days at once: website news and social posts too (2026-12-13)

- **Full refresh** on the Review queue now deletes the chosen days **as soon as it's pressed**, so the page empties
  right away: drafts still in review that were written on those days from website news or social posts (the page
  lists drafts by the day they were written, so drafts written today from older news go too), and the desk items
  behind them: website news, and LinkedIn/Facebook posts. Then it reads the websites again and, on Potomac24,
  the posts again (owner's choice: re-read, uses Apify credit; the last 7 days of the range at most; the Get social
  posts strip shows it), and writes every story from scratch.
- Kept: approved, published and rejected stories and their news; dismissed items; drafts being written right now;
  drafts not made from news (recordings, transcripts, Scoop Radar). When the posts can't be read again (Apify not
  set up, or Get social posts already running) they are kept, and their drafts are rewritten from what the desk has.
- A post merged into a story that is cleared goes with it; one merged into a kept story stays.

Code: `daily_desk.wipe_days`, `run_refresh(reread_social=…)`, `api/desk.py` (`start_refresh`, `_social_days`),
`tests/test_refresh.py`; `frontend/src/components/RefreshNews.tsx`, `lib/types.ts`.

## 35. Free photos of the people in a story, Openverse, and exact text on a picture (2026-12-13) ✅ 👀 🔑
When the outlet's photo can't be used, find a free one of the same person, place or object, and put words on it.
- **Portraits of public figures.** The Image panel search finds a public figure's own free portrait when the words
  are their full name: members of Congress get their official portrait (U.S. government work, public domain;
  open data from the unitedstates project, no setup), and anyone with a photo on Wikidata gets that Wikimedia
  Commons file with its licence (needs `BOT_CONTACT`). New drafts look up up to two public figures the AI names
  from the article (only names the article contains; never private people, suspects, victims or minors). An
  unedited "image keywords" prompt moves to the new version on start; an edited one is left alone.
- **No strangers' faces.** When a search turns out to be a person's name, the Pexels and Unsplash results for it
  are dropped: stock models must never pass for that person.
- **Openverse** (no key): openly licensed pictures from Flickr, museums and Commons, only licences that allow
  commercial use and changes (CC0, public domain, CC BY, CC BY-SA). All libraries are searched at once.
- **Add text to the picture.** Exact words in a dark band (top or bottom) and, optionally, the credit in a corner.
  Drawn by the server: instant, no AI. A copy goes first in the list and becomes the article image; the credit
  ends "· text added" (free licences ask to say a picture was changed). New text replaces earlier text. Refused
  for no-derivatives licences (CC BY-ND); CC BY-SA keeps its licence; an outlet's photo keeps its rights check.
- Wikimedia refuses apps whose User-Agent has no contact, so Commons search and Wikidata portraits stay off until
  `BOT_CONTACT` is set (an email or web address). Congress portraits and Openverse work without it. Set locally
  2026-12-13 (a Wikitech user page) and verified: Wes Moore, Glenn Youngkin, Muriel Bowser portraits found. 🔑 Add
  `BOT_CONTACT` and `UNSPLASH_ACCESS_KEY` on Render too. Results take turns between libraries, so each shows up.

Code: `services/images.py` (`_portraits`, `_congress_members`, `_find_people`, `_openverse`, `no_derivatives`,
`share_alike`), `services/photo_text.py`, `api/articles.py` (`/images/text`), `prompts_store.PREVIOUS_DEFAULTS`,
`writer.image_candidates`, `tests/test_free_images.py`; `frontend/src/pages/Review.tsx` (`AddImageText`),
`lib/api.ts`, `lib/types.ts`, `components/ConnectionsCard.tsx`.

## 36. No automatic news; choose which organizations to read (2026-12-18)
- **Automatic news is off by default** (Settings > Automatic news). While it is off, nothing is read or written by
  itself: the API's hourly loop, the GitHub cron, `/api/pipeline/trigger` (external cron) and Scoop Radar's 3-hourly
  check all skip. The `schedule:` was removed from `.github/workflows/pipeline.yml`; when the switch is on, the API
  runs the hourly check itself. "Collect new articles now" / "Check now" still run on request (whole list).
- While it is off, fresh news is listed as "Not written yet" (Write draft) instead of "queued", and anything still
  queued (at startup, when switched off, after a manual run / refresh / social run) goes back to that list, so
  nothing waits under "Being written" for a run that won't come.
- **News from** dropdown (review pages, the filter row; Daily Desks; inside the Refresh news / Get news and Get
  social posts dialogs): search, tick organizations (General News: websites grouped by state) or All. Kept per
  browser. Refresh reads, writes and (full refresh) clears only the chosen ones; Get social posts reads only their
  LinkedIn/Facebook pages (less Apify credit). Unknown ids are ignored; none left = a clear 422.

Code: `daily_desk.auto_news_enabled / set_auto_news / park_queued / org_choices / chosen_orgs`, `collect(queue_fresh=)`,
`step_scan(org_ids=)`, `wipe_days(org_ids=)`, `pipeline.auto_allowed / AutoOff`, `social_posts.pages(org_ids)`,
`api/desk.py` (`/orgs`, settings `auto_news`, `org_ids` on refresh and social), `radar.start_auto_check`, `main.py`;
`tests/test_auto_news.py`. Frontend: `components/OrgPicker.tsx`, `lib/grabOrgs.ts`, `FreeSources.tsx` (switch),
`RefreshNews.tsx`, `SocialPosts.tsx`, `Queue.tsx`, `DailyDesk.tsx`, `Dashboard.tsx`.
Checked locally on scratch SQLite: a real refresh of one organization read only it; nothing ran by itself in 5 min.

## 37. Find a story on the web without AI (2026-12-19)
- **Web search providers** (`.env`, all optional): DuckDuckGo HTML page and Bing News RSS (free, no key, on by
  default), your own SearXNG (`SEARXNG_URL`), Brave / Tavily / Exa (keys, left empty for now), and the `ddgs` library
  (`DDGS_ENABLED`, off: it presents itself as a browser and reads a robots-disallowed address). All that are on are
  asked at once and merged; one failing is reported and never stops the others. Order: `WEB_SEARCH_PROVIDERS`.
- **Review page > On the web** ("Find on web"): searches the source's own headline, opens the top `WEB_CHECK_PAGES`
  pages, and marks each Same story / Maybe / Other story / Couldn't read (words of the headline, its numbers, within
  4 days). It then lists the draft's numbers and names that are in no source and no same-story page ("Check before
  publishing"). It's saved as `fact_check.web_check` and kept by Re-run checks. It never changes the draft or blocks approval.
- **Social posts** with no readable link now use the same search instead of Bing only; undated results (DuckDuckGo)
  count only when the page itself shows a date.
- **Settings > Web search**: which providers are on, what each needs, and a test search (one provider or all).
- Setup instructions for SearXNG (Docker locally, or on Render) and the keys: `docs/potomac24/SEARXNG_SETUP.md`.

Code: `services/websearch.py`, `services/web_check.py`, `POST /api/articles/{id}/web-check`,
`GET /api/settings/web-search`, `POST /api/settings/web-search/test`, `social_posts.web_candidates`;
`tests/test_websearch.py` (conftest keeps tests offline). Frontend: `Review.tsx` (WebCheckCard),
`components/WebSearchCard.tsx`, `Settings.tsx`. `ddgs==9.16.1` in requirements.
Checked live locally: DuckDuckGo + Bing + ddgs searched in 1.6 s; the Ocean Atomics check found the story and flagged
two made-up details in a test draft; a made-up headline found no same-story page.

## 38. Google search through Apify; a post's story written from every page that tells it (2026-12-19) 🔑
- **Google (Apify)** is a new web search provider (`apify_google`): Apify's Google Search Results Scraper, past month,
  US, one page (~10 results). Uses `APIFY_TOKEN` (tokens tried in turn), capped by `APIFY_MAX_CHARGE_USD`. Off by
  default: `APIFY_GOOGLE_ENABLED=true`. About $0.0045 a search on the free plan (~1,100 searches for $5), but each
  takes **about a minute** (Apify starts a run). Against Google's terms, like the LinkedIn reading.
- **A post's story from all its pages:** the desk no longer stops at the first page that passes the same-story checks.
  It keeps up to `MAX_PAGES` (4): website news joined to the post, the post's own links, then web search results
  (`WEB_TRIES` 5 opened). The draft is one full article (about 400-700 words) from all of them plus the post. A post
  with no page stays a short brief (nothing is invented). The search puts the organization's name in front when the
  post's first line doesn't name it.
- **The story never says where facts came from:** Potomac24 desk drafts (and Rewrite of them) get an editor note:
  no LinkedIn, Facebook, post, website, press release or outlet; announcements and quotes are attributed to the
  organization or person. The post's source text now reads "TEDCO announced on ..." instead of "posted on LinkedIn".
  All sources stay listed on the Review page for editors.
- **Review > Source check** lists every page the search matched; ones that block the app are marked "read it
  yourself". An unreadable page is listed only when its search title and snippet carry most of the post's headline.

Code: `websearch._apify_google`, `social_posts.sources_for_post_item` / `style_note` (COMBINE_NOTE, NO_PLATFORM_NOTE),
`api/articles.regenerate_article`, `Review.tsx` (SourceCheck), `types.ts`. Tests in `test_websearch.py` and
`test_social_posts.py`.
Tried live locally (scratch SQLite): TEDCO's 3 posts of Dec 17-18 had no coverage elsewhere, so they became short
briefs with no platform words. The Dec 3 Space Phoenix post: Google found the story only on sites that block the app.
Big Idea CONNECTpreneur's LinkedIn is a **group**: its posts aren't public, so only its Facebook page can be read.

## 39. Research panel on Review; real pictures, the Potomac24 news card, AI pictures in one house style (2026-12-19) 👀
- **Review > Research** (replaces "On the web"): *How this draft was made*: what was searched for a post's story
  (words, searches used, when), every result with what became of it (Used in draft / Site blocks the app / Other
  story / No date / Set aside, with why), and the sources it was combined from. *Search again*: edit the words,
  pick the searches (Google through Apify unticked by default: a minute and credit), and **Add** any page to the
  draft's sources (`POST /api/articles/{id}/sources`), then Rewrite with AI to work it in.
- **Pictures** (the client disliked unrelated stock photos, fake-looking AI pictures and remakes that distort):
  - Real pictures first: every source's photo (each combined page and the post, all of a post's photos), the
    organization's website photo ("Company photo"), free portraits of people in the story. Stock photos are only
    searched when there's no real picture, never chosen on their own, and hidden behind "Show stock photos".
  - **Potomac24 news card** (no AI, `services/news_card.py`): the headline on charcoal with the brand's blue and
    red (no Potomac24 logo since 2026-12-22), the category, and the organization's logo (from its LinkedIn/Facebook page, else
    its website: `services/org_images.py`, cached a week). Made for every draft; chosen when there's no real photo.
    "Redraw news card" after editing the headline (`POST /api/articles/{id}/images/card`).
  - No automatic AI picture or remake (Daily Desk and card stories). "New AI picture" draws with FLUX.2 [dev]
    (`IMAGE_GEN_MODEL`) in one house style (`IMAGE_HOUSE_STYLE`: flat editorial illustration, never a fake photo);
    ~13 s, ~3 a day per free Cloudflare account. No brand name in the prompt (the model lettered it on).
  - Post photos are credited "Photo: TEDCO", not "TEDCO on LinkedIn".
- Render: if `IMAGE_GEN_MODEL` is set to flux-1-schnell there, clear it (or set flux-2-dev).

Tried live locally (scratch SQLite): TEDCO's Space Phoenix post brought TEDCO's LinkedIn logo onto the card, the
post's photo stayed the default, the trail listed 17 search results with reasons; FLUX.2 [dev] drew a clean
illustration in 13-14 s.

## 40. Photos from other coverage, pictures by link, one press reads an organization's posts too (2026-12-19) 👀
- **Photos from other coverage:** every web search of a story (Research > Search again, and the picker's new **Find
  photos in other coverage**) keeps each opened page's main photo; photos of pages that tell the same story (or
  maybe do) are added to the picture list as "Other coverage", never chosen on their own, rights to confirm.
  A Daily Desk website story with no photo of its own searches other coverage while it is written (free searches
  only, never Google through Apify); a post story offers the photos of same-story pages that block the app when
  the search result has one (Bing News thumbnails). Sites whose robots.txt refuses programs are not read, photos
  included: live, citybiz.co, medamd.com and tedcomd.com refused; PR Newswire gave its photo.
- **Add a picture from a link** (picker): a picture's address, or a page's (its og:image is taken); at least
  300 x 200; credited to its website unless the editor gives a credit; becomes the image, rights to confirm.
  `POST /api/articles/{id}/images/link`. (Upload a photo was already there.)
- **Refresh news > Just new ones** for Potomac24 has **Also read their LinkedIn and Facebook posts**: on by default
  when some organizations are chosen under News from (one press: website and web news, then the posts), off for the
  whole list (Apify credit). `RefreshIn.social`; at most the last 7 days of posts; already-read posts are skipped;
  when Apify isn't set up the status says why.

## 41. Google side window on Review: top news from Google, Search again (2026-12-19) 👀
- **Google top news** button in the Review header (and a link on the Research card) opens a side window on the
  right. Wide screens keep the draft usable beside it; phones get it full width. Esc or ✕ closes it.
- It lists Google's **top 5** for the story laid out like Google's page: site, address, blue headline, date and
  snippet. **Show N more** reveals the rest (up to 10 are kept). Each result has **Add**, which adds the page to
  the draft's sources (same as the Research card), or shows **Already a source**.
- **Search again in Google**: the words can be changed. It runs Google through Apify (past month, US), takes
  about a minute and uses about $0.005 of Apify credit. A seconds counter runs while it searches, and a search
  keeps running if the window is closed. Results are saved as `fact_check.google`, and a recheck keeps them.
  `POST /api/articles/{id}/google {query?}`: 409 if the Google search is off, 422 for fewer than 2 words, 502
  when Google fails. With no words given it repeats the last search, else the draft's post search, else the
  source headline.
- **Open in Google ↗** opens Google's real results page in a new tab, free and instant. Google's own page can't
  be shown inside the app, because Google refuses to load in other sites' frames.
- Before the first search, the window shows the Google results the draft's own search kept, titles only.
- Live check, scratch database: TEDCO / Space Phoenix returned 2 results in 32 s.

## 42. News from filters the review pages; refreshed days show by themselves (2026-12-20) 👀
- On the Potomac24 and General News Review pages, **News from** now also filters the cards: only drafts written
  from a Daily Desk item (website, web news or post) of the chosen organizations show, and the tab, type and topic
  counts follow. Drafts not made from the Daily Desk (hand picks, recordings) show only under all organizations.
  `GET /api/articles?org=<id>&org=<id>`. Another choice goes back to page 1.
- Empty page with organizations chosen: "No drafts from TEDCO from …", with **Refresh news** and **Show all
  organizations**.
- Pressing **Refresh news / Get news / Get social posts** for days other than yesterday + today now loads those
  days at once (before, the page stayed on **Fetch news**, so the new drafts never appeared by themselves). The
  cards then appear as the drafts finish.

## 43. Settings: choose the AI order and the web searches (2026-12-21) 👀
- **AI order** (Settings, new card): two lists, **Writing, rewriting & review** and **Reading articles**. Move a provider
  up or down and switch it off; the first one is asked first and the next takes over when it is busy, out of quota or fails.
  Applies at once, also to jobs already waiting. **Built-in order** goes back (with a confirm). Saved in `app_settings`
  (`provider_prefs`), read by the router (`route_providers`); the built-in per-task orders are unchanged until you save one.
- **Web search** (same card as before): the same list for the searches, plus switching **Google (Apify)** and **ddgs** on
  from Settings (Google asks first: it uses Apify credit and takes about a minute). All searches still run together; the
  order decides whose results are listed first. A provider with no key shows "not set" and can't be switched on.
- Guards: at least one provider stays on (the page explains it; the server refuses too).
- Checked: backend `pytest` (10 new in `tests/test_provider_prefs.py`), frontend `tsc`, `vite build`.
  Not tried in a browser yet. `test_openai_compat.py::test_not_available_without_keys` fails on this machine without
  these changes too (a FreeModel key in the local environment).

## 44. Settings: drag to reorder; choose the models inside each free AI provider (2026-12-21) 👀
- The order lists (AI order, Web search) can be dragged by the handle on the left; the up/down arrows were squeezed into
  dots and are full size again.
- **Models inside each provider** (AI order card, under each tab): FreeModel, NaraRouter, TokenHarbor and OpenRouter each
  try a list of models on the same key. Drag or move them, switch one off, **Add** a model name to try (kept as "Added by
  you", removable), and **Test** one model (one tiny request; shows the answer and seconds, or the error). Separate for
  Writing and Reading, like the AI order. **.env models** goes back (with a confirm).
- Saved in `provider_prefs` "models"; `OpenAICompatProvider.models_for()` uses it, else the `.env` lists. A model added to
  `.env` later is appended. API: `GET /api/settings/ai-models`, `PUT|POST …/ai-models/{tier}/{provider}[/reset]`,
  `POST /api/settings/ai-models/test`. Gemini and Groq use one model each, so they have no list.
- Checked: backend `pytest` (5 new), frontend `tsc`, `vite build`. Not tried in a browser yet.

## Ideas for later
- Mark the old published article as "superseded" when its update is published.
- Quick edits on a selected paragraph only, not just the whole draft.
- Move the source list into its own table if it grows past a few hundred organizations.

## Not possible without extra access
- **LinkedIn**: no official access to other organizations' pages (the API only serves pages you admin). Covered
  on demand through Apify instead (#28).
- **Facebook**: no official access without page admin rights in the Meta Graph API. Covered through Apify (#28).

## 45. Google through Apify by default; word counts and a word range; Rewrite reads the web (2026-12-21) 👀
- **Google (Apify) is the default search:** on by default (`APIFY_GOOGLE_ENABLED=true`; it still needs an
  `APIFY_TOKEN`) and first in `WEB_SEARCH_PROVIDERS`. Research > Search again ticks it by default (untick it for a
  quick, free search). A choice saved in Settings > Web search still wins. The Daily Desk's background photo search
  for website stories still skips it (a minute and credit for each draft).
- **Word count:** every draft card ("612 words") and the Review page ("612 words · 3 min read" under the
  subheadline; live in the Body label while editing). Counts the story body only: not the headline, subheadline,
  link addresses or the "How to get involved" box. Server `draft_info.word_count`, browser `lib/words.ts` (same rule).
- **Word range for Rewrite with AI:** presets Any / Short 250–350 / Standard 400–600 / Long 700–900, or From/To
  (50–3,000). Kept per browser. It is the last line of the editor note, so it wins over the prompt's, the tone's
  and the desk's lengths; the writer is told to write shorter rather than add anything the sources don't say. The
  toast reports the length it came out at, and says why when it is short.
- **Read Google and other web results first** (Rewrite, on by default, kept per browser): searches the story with
  every search that is on (reuses the editor's last Google search from the Google panel instead of a new one),
  opens up to 8 result pages, and adds at most 4 that are judged **the same story** to the draft's sources, then
  writes from all of them. "Maybe" and other stories are never added. The result is saved as
  `fact_check.web_check` (Research card) and `fact_check.web_rewrite` (what was added, what couldn't be read).
  Takes about 1–3 minutes with Google; a seconds counter runs on the button.
- **Short headlines:** a headline of under 6 meaningful words matched every page (the word check can't judge so
  few words). The rewrite's web reading now judges pages against the headline plus its source's opening lines.
- **Fixes on the way:** Rewrite of a story-cluster draft now keeps pages added to the draft (before, it wrote from
  the cluster's articles only and dropped them); a rewrite keeps `source_check`, `web_check` and `google` (as
  Re-run checks already did) instead of wiping them.

Code: `config.py`, `websearch.py` (unchanged logic), `web_check.for_rewrite` / `saved_google_hits` / `check(extra_hits,
pages, judge_by)`, `api/articles.regenerate_article` / `_add_web_pages`, `writer.word_range_note`,
`schemas.RegenerateIn` (`min_words`, `max_words`, `use_web`), `models.GeneratedArticle.word_count`;
`tests/test_rewrite_length_web.py` (8 new). Frontend: `lib/words.ts`, `Review.tsx` (Regenerate), `Queue.tsx`,
`ResearchCard.tsx`, `types.ts`, `api.ts`.

## 46. A website story's first draft combines the same story from other sites, with their photos (2026-12-21) 👀
- When a Daily Desk **website** story is first written (hourly run, Refresh, Write draft; Potomac24 and General
  News), it now searches the same story with every search that is on (**Google through Apify** first), opens up to
  8 result pages, and writes from its own page + its organization's LinkedIn/Facebook posts that passed the checks +
  up to 4 pages judged **the same story**. "Maybe" pages and other stories are never used. Post stories already did
  this (#38).
- **Photos:** the added pages' own photos join the picture list as source photos; same-story pages that block the
  app give only their photo ("Other coverage"). Another story's photo never comes in. Nothing is chosen over the
  story's own photo (or the news card when it has none); rights to confirm.
  Pictures from stock libraries on other outlets' pages (AdobeStock, Getty, Shutterstock, ...) are never offered.
- Research card: "Also written from the same story on …" and the search's results (`fact_check.web_check`).
- Several sources always get the "combine into one complete article" writer note (before: only with a post).
- `DESK_COVERAGE_SEARCH=true` (default). With Google on it adds about a minute and $0.0045 of Apify credit per
  draft (a 30-draft refresh: roughly 15 more minutes with 2 drafts at a time, ~$0.14). Turn it off to go back.
  A failing search never stops the draft. Events aren't searched.
- **LinkedIn:** the organization's own LinkedIn/Facebook posts (read through Apify) are combined as before. Other
  people's LinkedIn posts can't be searched or read: LinkedIn has no public search and asks programs not to read
  its pages, so LinkedIn results from Google are not used.

Code: `daily_desk._coverage` / `write_item`, `web_check.coverage` / `fuller_headline` / `same_pages` / `read_pages`,
`social_posts.style_note`, `config.desk_coverage_search`; `tests/test_daily_desk.py` (3 new). Frontend:
`ResearchCard.tsx`, `types.ts`.

## 47. Every story's links become the story: short links opened, PDF reports read, blocked sites read through Apify (2026-12-21/22) 👀
Client example: TEDCO's LinkedIn post about its DefTech impact report (draft 519) had only two lines of facts and two
LinkedIn short links. The client's article came from what those links lead to: the 32-page PDF report (every figure,
the companies, the background) and the DefTech program page. The app couldn't follow either before. Owner: the same
mechanism for LinkedIn, Facebook and website / news-site stories.
- **LinkedIn short links (lnkd.in) are opened** to find the real page (owner's choice: LinkedIn's robots.txt asks
  programs not to). **Facebook's redirect links** (l.facebook.com/l.php?u=...) are unwrapped. The real addresses are
  kept with the post, so a rewrite doesn't open them again; the "How to get involved" box shows the real links.
- **Linked PDFs are read** everywhere a page is read (reports, studies, guides). A report's fact sheet reads up to
  ~24,000 characters (an article: 9,000) and asks for every finding: figures, period, who made and funded it, named
  examples, background.
- **Every page that turns the app away is read through Apify** (owner 2026-12-22: "we need read all blocked pages";
  tedcomd.com's Cloudflare refuses the app for its pages and PDFs). Website Content Crawler, at most two runs for all
  the blocked pages of a step: plain downloads (~1 min, ~$0.004) then a browser from residential addresses for what
  is still refused (~$0.015 a page). Used for: a post's links; a **website story's own page** and its linked
  documents; every **same-story page from the web search** that blocks the app (post search and the website coverage
  search / web check, only results that look like the same story); **Add to draft**; drafts composed from
  hand-picked articles; the **organizations' news and events listing pages** the scans and the hourly run read (a
  site that refuses the app is listed from its own page: its feeds and sitemaps can't come through Apify); opening an
  article from a scan, opportunity pages, re-reading a draft's sources for links; and the **hourly run's article
  pages** (blocked ones read together in one run after the others).
  - Blocked pages asked for within 3 seconds of each other share one run (a scan reads 6 feeds at once), and only one
    Apify run goes at a time (the free plan's memory). A page read is kept for half an hour (never paid twice); a page
    Apify couldn't read either isn't tried again for half an hour.
  - Limits: `APIFY_READER_PAGES_PER_HOUR` (40, all features; at most about $0.60 an hour) and
    `APIFY_READER_PIPELINE_PAGES` (10 blocked articles per hourly run; the rest keep their feed summary, as before).
    `APIFY_READER_ENABLED=false` turns it all off. Never for private addresses.
  - Not through Apify: RSS/Atom feeds, sitemaps, wp-json, calendars (.ics), search pages and logos. The crawler only
    returns web pages and documents (tested: it returns nothing for an XML sitemap).
  - Local test: TEDCO's /news, /press-releases and /events (all refuse the app) scanned together: one Apify run,
    59 seconds; the news and press release lists came back (10 items each, the DefTech release among them). Its
    events page lists no machine-readable events (no schema.org Event), so it gives none, through Apify or not.
- **Links a story shares are followed and checked by an AI reader**: every link in a post (up to 3); in a website
  article only its own documents (PDF links, and links whose words say report / study / learn more / fact sheet /
  ...; not sign-up links, people or companies). The news itself / the report → the story; the organization's or
  program's own page ("Learn more about DefTech") → **background only** (the closing paragraph); about something
  else → left out, with why.
- **Report stories:** the writer is told to build the story on the report's findings, name the organization and
  program in the headline and first sentence, keep every figure exactly (no rounding), not invent a release date
  or a city dateline, and credit conclusions to the report. The automatic "too close to the source" rewrite (every
  draft) now gets the story's instructions too and keeps names, numbers and dates exactly (it used to blur
  "TEDCO's DefTech" into "a Maryland initiative").
- **Rewrite** of a Daily Desk draft (post or website story) first reads the links it hasn't read yet (older drafts
  like 519 get their report this way), once per link.
- Review page, Source check: **Links the post or article shares**, each with what became of it (combined /
  background only / different story / couldn't be read).
- Local tests (scratch SQLite, real lnkd.in, Apify, Google and AI):
  - the LinkedIn post: written from the report, the program page (background) and the post, 421-481 words, fact check
    pass, with the client article's figures; Apify about $0.02; 2-4 minutes;
  - TEDCO's press release (blocked, read through Apify): written from it, the PDF it links to and 3 same-story pages
    from other sites, 434 words, fact check pass, with the press release's quotes; about 8 minutes (Apify runs and
    the free AI's rate limits).

Code: `social_posts.resolve_short` / `expand_links` / `unwrap` / `_read_links` / `post_link_pages` /
`linked_documents` / `story_link_pages` / `check_linked` / `ai_linked_role` / `read_links_for_draft` / `REPORT_NOTE` /
`background_note` / `APIFY_SEARCH_PAGES`, `daily_desk.write_item`, `web_check._apify_retry` / `read_pages`,
`extract.extract_pdf` / `extract_response`, `picked.store_picks(via_apify=)`, `fetch/apify_reader.py` (new),
`writer.DOCUMENT_ASK` / `REWRITE_KEEP`, `api/articles` (regenerate, add_source), `draft_jobs`, `config.apify_reader_*`;
`fetch/http.polite_get(apify=)` / `NotAllowed`, `extract.fetch_and_extract(apify=)`, `website.from_listing_page` /
`events.from_event_page` / `sources.fetch_source(apify=)`, `pipeline.step_extract` / `_through_apify`;
`tests/test_post_links.py` (18 new), `tests/test_blocked_pages.py` (10 new). Frontend: `Review.tsx` (PostLinks),
`types.ts`, `PipelineStepper.tsx` (pages read via Apify).

## 48. The same post on LinkedIn and Facebook is one story; Facebook posts keep their real picture (2026-12-22) 👀
Drafts 533 and 534 were TEDCO's DefTech post, written twice: once from LinkedIn, once from Facebook (same text, only
the links differ: lnkd.in on LinkedIn). A post was only matched against website news, never against the
organization's post on its other page. Draft 534's picture was the photo's page on facebook.com, which a browser
can't show as a picture.
- A new post whose text matches (links aside, 60% of meaningful words, at least 8 of them) a post the same
  organization put on its other page within 3 days joins that post's story, like website news does. The story is
  written once, from both posts, every link either shares (each read once) and both photos to pick from. Posts
  of one organization that say different things stay separate stories.
- Facebook posts: the picture file (`photo_image` / `thumbnail` on fbcdn.net), never the photo's page; with only a
  page link, no picture rather than a broken one.
- Local check with the real TEDCO posts (Apify's stored results, scratch SQLite): 1 story + 1 merged post; the
  Facebook picture loads (JPEG).
- Not changed: drafts already written (533 / 534) stay as they are. Facebook and LinkedIn photo addresses expire after
  a few days (fbcdn `oe=`, licdn `e=`); the app doesn't keep its own copy yet.

Code: `social_posts._first_image` / `_picture`, `find_match` / `same_post`, `sibling_posts` / `with_sibling_links`,
`sources_for_post_item`, `read_links_for_draft`; `tests/test_cross_posts.py` (5 new).

## 49. People a post names are read from their LinkedIn profiles (2026-12-22) 👀
Draft 532: TEDCO's post congratulating its intern Maya Fisher on her master's degree was too short for a story. It
names her and links her LinkedIn profile, which the app never opened (every LinkedIn link counted as "social"). The
client's editor wrote the story from the post and her profile.
- The people a post names are kept with it: LinkedIn's post reader returns them as mentions; profile links in a
  post's text (Facebook too) count. Posts stored before this (532) get them from the post's public LinkedIn page,
  read once (no sign-in needed).
- When the story is written or rewritten, their profiles are read through Apify (HarvestAPI profile reader: no
  LinkedIn account, no e-mail search, about $0.004 a profile, at most 3 a post, all in one run). Each profile is
  read once and kept 30 days. A short post naming someone is no longer left as "too short".
- A profile is a source: headline, about, current role, earlier roles (titles only), education (not the school the
  news names: profiles word the same degree differently, and writers took it for a second one), top skills. The
  writer leads with the news and keeps the organization's congratulations, then says who the person is in general
  terms: no other employers or schools, no dates, no skill lists, no quotes, never "LinkedIn". A short post with a
  profile is a 200-350 word story instead of a 120-250 word brief.
- Review: "Links the post or article shares" lists the profile as "Read for who this person is".
- Settings: `DESK_READ_PROFILES=true` (false = not read), `APIFY_PROFILE_ACTOR`.
- Local check (scratch SQLite, the real post and profile, real writer): Maya found on the public page, profile read,
  story 150-200 words in the editor's shape; fact check pass. Locally the writer was Groq gpt-oss-120b (it sometimes
  ends on a comment of its own or comes out short); on the live site Gemini writes first.
- To fix draft 532: Rewrite it (the rewrite reads the profile).

Code: `fetch/linkedin_profiles.py` (new), `social_posts.from_linkedin` / `from_facebook` / `_post_note` / `store`,
`post_people` / `people_pages`, `sources_for_post_item`, `read_links_for_draft`, `style_note` / `PEOPLE_NOTE` /
`PEOPLE_BRIEF_NOTE` / `_is_post`; `config.desk_read_profiles` / `apify_profile_actor`; `Review.tsx` (person);
`tests/test_people_profiles.py` (8 new).

## 50. All news is written in Reuters style (2026-12-22) 👀
The client asked for Reuters style. Every writing prompt said "AP style".
- One Reuters style block (`prompts_store.REUTERS_STYLE`) is added to every call that writes or changes a story:
  first drafts, rewrites (all writers: website and social stories, transcripts, workspace, funding / pitch / event
  cards, Scoop Radar, published-story updates), originality rewrites, Polish and headline ideas.
- The rules: a one-sentence lead (25-35 words) ending with the attribution; inverted pyramid; paragraphs of one or
  two sentences; "said" (once a paragraph, name before verb; never "stated / noted / shared / added"); no praise or
  hype in the writer's voice (only inside quotes); full name and title first, then surname, no Mr./Ms./Dr.; dates
  as "Dec 18" (Jan, Feb, Aug, Sept, Oct, Nov, Dec; March-July spelled out); one to nine in words, figures from 10,
  "%" and "$1.2 million"; abbreviations spelled out first; American spelling; sentence-case headlines in the present
  tense (abbreviations keep their capitals).
- Not taken from Reuters: weekdays ("said on Friday"): the AI doesn't reliably know a date's weekday, so dates are
  used; and no "(Reuters) -" dateline tag.
- Built-in prompts say "Reuters style" now. On the next start, a newsroom's prompts still on the old built-in "AP
  style" text move to the new ones (Settings shows them); prompts edited in Settings are kept, but "AP style" in them
  is read as Reuters style when writing.
- Review: the Tighten hint says Reuters style.
- Local check (TEDCO intern story, scratch SQLite): drafts open with a Reuters lead ("Maya Fisher, a marketing and
  communications intern at the Maryland Technology Development Corporation, earned ..., TEDCO said."), "Dec 18",
  no hype words outside quotes. The local fallback writer (Groq gpt-oss-120b; Gemini didn't answer locally) still
  sometimes puts the post's date on the event or lists too much of a profile; on the live site Gemini writes first.
- Drafts written before stay as they are: Rewrite one to get Reuters style.

Code: `prompts_store.REUTERS_STYLE` / `house_system` / `PREVIOUS_DEFAULTS` (AP -> Reuters); `writer.write_article` /
`rewrite_article` / `headline_options` / `polish_body`; `workspace.context` / polish; `Review.tsx` (Tighten hint);
`tests/test_reuters_style.py` (4 new).

## 51. News card studio: templates in HTML/CSS; no Potomac24 logo on cards; designs for AI pictures (2026-12-22) 👀

- The plain news card (server, no AI) no longer carries the potomac24 wordmark; the story's label moved to the top
  left.
- Review > Images > **Design a news card** opens the card studio: 10 templates (Charcoal classic, Photo overlay,
  Split, Magazine, Broadsheet, Bulletin, Bold block, Minimal, Snapshot, Quote), each with its own layout, fonts,
  border and colour, shown as live previews with the story's headline. The editor changes size (wide 1200 x 675,
  square 1080 x 1080, tall 1080 x 1350), the picture (any of the draft's photos or AI pictures, or none), headline,
  label, date, organization and logo, headline font (12 Google fonts), border (none, thin frame, double line, thick
  edge, rounded, corner marks) and accent colour. The headline is sized to fit; a note says when it can't.
  The last template and look are remembered in the browser.
- The card is drawn in the browser (HTML in an SVG foreignObject, onto a canvas, saved as JPEG; only the letters on
  the card are embedded from Google Fonts). **Use this card** uploads it and makes it the article image (provider
  `design`); **Download** saves it for social media. A card with another outlet's photo keeps that photo's credit
  and needs rights confirmed before approving.
- New AI picture: a **Design** choice adds a border or layout to the prompt (plain, white border frame, editorial
  poster, rounded panel, round badge, paper collage, duotone blue).
- Checked locally: all templates and sizes exported to JPEG in headless Edge with their fonts.

Code: `frontend/src/components/cardstudio/` (`templates.tsx`, `CardCanvas.tsx`, `render.ts`, `NewsCardStudio.tsx`);
`GET /api/articles/{id}/images/photo` (only the draft's own pictures, so the browser may draw them);
`POST /api/articles/{id}/images/design`; `image_edit.DESIGNS`; `news_card.render` (no wordmark);
`tests/test_news_card.py` (2 new), `tests/test_image_text.py` (1 new).

## 52. Every draft is at least 700–800 words; 900–1,000 when the sources are detailed (2026-12-22) 👀
Client: "Some news are very short cause stories are short. Can we always draft news 700-800 words minimum. If sources
have detail and many sources then we can draft 900-1000 words."
- **Length:** every first draft and every rewrite without a word range asks for **700–800 words** (never fewer than
  700, aim for about 750). **900–1,000** when the sources are detailed: a report (PDF), three full articles or pages,
  or two with 8,000+ characters between them. A person's LinkedIn profile doesn't count as detail. Applies to every
  writer: Daily Desk / General News, composed drafts, clusters, transcripts, funding / pitch / event stories, Scoop
  Radar briefs, updates. An editor's own length still wins: a word range, Brief (250–350), Detailed (now 900–1,000)
  or a length in their note.
- **Thin sources (owner's choice):** when the facts run out, the AI fills the length with **general background** from
  well-known public knowledge, closest to the story first: the organization or program (what it is, who runs it,
  when it started, other programs), then the subject in the region. Never anything new about the news itself (no
  names, numbers, dates, quotes, plans or outcomes the sources don't give), no textbook explanations, never in the
  lead. The writer lists every background sentence; the fact check is told they are background (it doesn't fail the
  draft for them, but flags one that looks wrong or adds specifics); the Review page shows them under the fact check
  as **"General background to check"**. Re-run checks keeps the ones still in the text.
- Rewrite with AI: presets **Auto** (the rule above; was "Any") / Short 250–350 / **Standard 700–800** / **Long
  900–1,000**. The toast says how many background sentences there are to check.
- Built-in prompts move to the new lengths when the server starts (prompts edited in Settings are left alone; the
  length rule overrides their length anyway). Social post notes no longer ask for 120–250 / 200–350-word briefs.
- Tried locally on a three-line TEDCO post: 710 words, fact check passed; the background was TEDCO, its Maryland
  Innovation Initiative and Maryland's research economy, then general points on funding young companies. With news
  this thin most of a 700-word story is background, so editors should read that list before approving.

Code: `writer.length_note` / `draft_length` / `detailed_sources` / `BACKGROUND_RULE` / `background_in`,
`writer.fact_check(background=)`, `writer.word_range_note`, `prompts_store` (lengths, `LENGTH_CHANGES` migration, Reuters
exception for background), `social_posts` notes, `api/articles.recheck_article`; `tests/test_draft_length.py` (4 new).
Frontend: `lib/words.ts`, `Review.tsx` (background list, toast, hints), `types.ts`, tone labels in `NewsScan.tsx`,
`LiveDesk.tsx`, `OpportunityStoryDialog.tsx`, `Radar.tsx`.

## 61. Potomac24's own writing style; Review looks like the live site; no Daily Desk menus ✅ (2026-12-28, not deployed)

- **Style:** measured on the 300 newest stories of potomac24.com. New drafts and rewrites use it instead of Reuters style:
  Title Case headlines of 8–14 words, one-sentence lead, paragraphs of 1–2 sentences, "said", months in full, no comma
  before "and" in lists, no subheads in short news, bold Date / Time / Venue lines at the end of event stories. Saved
  prompts that say "Reuters style" or "AP style" are read as Potomac24 style. Length stays 700–800 words (the site's own
  stories are mostly 135–400): the owner was asked.
- **Review page:** the story shows as on potomac24.com (logo, category line, headline, byline, picture, caption, body, with
  the site's fonts and sizes), always light. **Full page** hides the tools and adds the site's menu and Latest News.
  Settings, the photo rights question, subheadline and fact sources sit outside the page. Draft cards and the dashboard
  use the site's headline font.
- **Daily Desk:** the three menu items, search entries, links and mentions are gone. The pages still open at `/desk`,
  `/medtech-news/desk` and `/general/desk`; the hourly run and Refresh news don't depend on them.
- **News card studio:** the saved card now matches the preview (Bold block's headline was cut off), and template previews
  are no longer cut on the right.
- Maryland MedTech: "People" is now **Medtech Leaders**.

Code: `prompts_store.P24_STYLE`, `writer.site_headline`; `components/SitePage.tsx`, `.site-page` in `index.css`,
`Review.tsx`, `StoryBody.tsx`, `cardstudio/render.ts` (`BASE_CSS`, `frozenCopy`), `NewsCardStudio.tsx` (`Scaled`);
`tests/test_potomac24_style.py`.

## 60. Pictures anywhere in the story ✅ (2026-12-25, not deployed)

On every Review page (Potomac24, MedTech, General), an editor can put any number of pictures between the paragraphs.

- **Add pictures to the story** (or the small **+ Picture** button between two paragraphs) opens a window: choose several
  of the article's pictures, upload one or more files with a credit, and say where they go.
- **Drag and drop:** a thumbnail from the Images list, files from the computer, or a picture already in the story. A line
  shows where it will land.
- Each placed picture can be moved up or down, given a caption, or taken out. Changes save at once, with **Undo**.
- **Edit text** shows a picture as one short line, `[Picture 1: caption]`. Move the line to move it, delete it to remove it.
- **Rights:** an outlet's photo inside the story needs "We have rights" like the main picture; approving warns otherwise.
- The AI and the checks never see the pictures. Rewrites and quick edits put them back at about the same depth. The PDF
  shows them.

Stored as normal Markdown image lines in the story text: no database migration.
Files: `backend/app/services/body_images.py`, `frontend/src/lib/bodyImages.ts`, `frontend/src/components/StoryBody.tsx`,
`frontend/src/pages/Review.tsx`. Tests: `backend/tests/test_body_images.py`, `frontend/tests/bodyImages.test.ts`.

## 59. Source list popup on the review and Daily Desk pages ✅ (2026-12-25, not deployed)

**Source list** (next to the main button) on Potomac24 and MedTech News Review and both Daily Desks opens the page's list in a popup, so editors no longer leave the page to see links or add a source.
- **Potomac24:** the same popup as on the Potomac24 news page: links, search, Add organization, edit, remove, import. "Test or follow" goes to that organization's feeds there (`/sources/potomac24?feeds=<id>`).
- **MedTech:** people first, with their photos and organization (press it: another popup with all its links); organizations in the second tab; links, search, Add organization, Add person, edit; opening one shows its links to add, confirm or remove.
- **Links in the MedTech forms:** Add/Edit person and organization take any number of links ("Add another link"). A link that isn't a social page can be marked News page or News feed (RSS): only those are read for news; before, every pasted address became a plain website. `POST /api/medtech/links` takes `kind`. The Edit forms (the pencil in the list) show every link it has, to change, remove or add to; `PUT /api/medtech/links/{id}` corrects one and keeps the old address as removed, so an update can't bring it back.
- General News has no button: its websites are a fixed file, not editable in the app.

Code: `components/SourceListButton.tsx`, `pages/MedtechSourceList.tsx`, `lib/useMedtech.ts` (shared with `MarylandMedTech.tsx`), `pages/MedtechForms.tsx`, `services/medtech.new_link`.

## 58. "Being written" shows only the page's own stories ✅ (2026-12-25, not deployed)

The box on every review page listed the stories of all three news lists, so MedTech News Review showed Potomac24 stories. Each page now lists, counts and clears only its own; the menu badges too. `GET /api/draft-jobs` gives each job's `stream`; `POST /api/draft-jobs/clear-finished?stream=` clears one list.

Tests can no longer reach the database in `.env` (`backend/tests/conftest.py`): one had started a real news run once automatic news was on.

## 57. Claude (paid) only for manual fetch and manual writing ✅ (2026-12-24, not deployed)

Automatic news never uses Claude, whatever is switched on in Settings > Claude: scheduled runs are wrapped in `claude.free_ai_only()` (`pipeline.execute`). News an editor fetches (Refresh news, Get social posts, Check now) and drafts an editor asks for use Claude when its switch is on. The switches are off to start with.

## 56. Dashboard: Potomac24 and Maryland MedTech only; news from the MedTech list ✅ (2026-12-24, not deployed)

**Dashboard.** Two sections and nothing else. Potomac24 news: numbers, organization cards, newest drafts. Maryland MedTech: numbers, the list's sections with their drafts, newest drafts. The run steps, intake chart, source health, topics and recent runs are gone (`PipelineStepper.tsx` removed).

**News from the Maryland MedTech list** is a third news stream, `medtech` (no migration needed), with **MedTech News Review** (`/medtech-news`) and **MedTech Daily Desk** (`/medtech-news/desk`).

- **Websites and feeds:** the organizations' news pages and feeds. News pages without dates: the newest links are opened to read theirs.
- **Posts:** LinkedIn and Facebook pages of the organizations and the people, with Get social posts or Refresh news. Uses Apify credit, so never by itself.
- **Not read:** links still to check; the website of a buyer or parent (unless an editor added the link); organizations the Potomac24 list already reads.
- **News check:** an AI leaves out greetings, team photos, look-backs, newsletters and bare journal papers. They stay on the MedTech Daily Desk with the reason and Write draft. If no AI answers, nothing is held back.
- **Automatic:** only while Settings > Automatic news is on. Pages every 6 hours, up to 3 drafts per hourly run, after Potomac24. Settings: `MEDTECH_AUTO`, `MEDTECH_SCAN_HOURS`, `MEDTECH_MAX_DRAFTS_PER_RUN`, `MEDTECH_LOOKBACK_HOURS`.
- LinkedIn posts are now matched to the page they were read from (some people's posts came back under another profile name).

Real read on a scratch copy: 41 organizations, 191 items, 13 from the last week. 6 of those were a lab's list of journal papers (now left out by a fixed rule), 6 were newsletters and look-backs, 1 was news. 10 sites refuse the app (403).

Code: `backend/app/services/medtech_news.py`, `backend/app/api/dashboard.py`, `frontend/src/pages/Dashboard.tsx`, `frontend/src/lib/streams.ts`. Tests: `backend/tests/test_medtech_news.py`.

## 55. Review page: organization cards, filters in a popup; automatic news; start empty (2026-12-24) 👀
Owner: switch on automatic reading and writing, clear all current news, move the filters and refresh buttons into a
popup, and show every organization as a card with its number of drafts.
- **Organization cards** on Potomac24 News Review: logo, name, drafts in review (all days) and when the newest was
  written. Pressing a card shows exactly those drafts (all days, also an outlet on the hidden list such as Eventbrite);
  pressing it again shows every organization.
- **Filters & refresh** opens a popup with Refresh news, Get social posts, dates (new: All days), organizations, type,
  topic, order and hidden outlets. The page keeps the status tabs, the search and the filters in use (× takes one off).
  General News Review has the same popup (Filters & get news, with the states), without cards.
- The texts follow the Automatic news switch, and the page reads new drafts every minute while it is on.
- **Clearing the news:** `python -m scripts.clear_news` says what it would delete; `--write` backs up to
  `Assets/private/` (not in git) and deletes; `--restore FILE --write` puts it back. Approved and published stories
  stay unless `--published`. Pictures are never deleted. Practised on a copy of the live data, restore included.
- **Automatic news** reads 14 of the 15 organizations every hour (CONNECTpreneur has only LinkedIn) and writes up to 6
  drafts a run. LinkedIn and Facebook posts are still read only with Get social posts. General News stays manual.

Code: `daily_desk.org_drafts`, `GET /api/desk/orgs/drafts`, `org_images.logos`, `scripts/clear_news.py`,
`tests/test_clear_news.py`, `tests/test_auto_news.py`. Frontend: `components/OrgCards.tsx`, `pages/Queue.tsx`,
`lib/deskSettings.ts`.

## 54. Maryland MedTech: people, organizations and all their public pages (2026-12-24) 👀
Owner: a new menu "Maryland MedTech" with its own tables, holding everything about the people in Ecphora Capital's
[Who's Who of Maryland MedTech](https://ecphoracapital.com/whos-who/), following the links: the people's social pages,
their organizations, the organizations' social pages. **News from these comes next** (step 2, not built).
- **Menu > Intelligence > Maryland MedTech:** a People table and an Organizations table, with search, section and link
  filters. Opening a row shows the profile (about, work history, education, awards, publications, patents) and the
  links, which editors can add, confirm or remove (a removed link never comes back).
- **Update** follows the links in four steps and only does what is missing: the directory page; LinkedIn profiles
  (Apify, $0.004 each, never e-mail or phone); organization websites (free; blocked ones through Apify) for social
  pages, news page, feed and description; a free web search for other accounts and biographies.
- Accounts found by name are marked **to check** (orange dot) until an editor confirms them.
- Nine organizations' websites belong to someone else (Harpoon Medical's link opens Edwards): the page says so.
- **The client adds their own** (owner, same day): Add person (LinkedIn, role, section or a new section, an organization
  or a new one, photo), Add organization, Edit, Remove, and Read now for one person or organization. An update never
  undoes an editor: changed fields stay, removed people and organizations don't come back.
- **Order for going live:** deploy first (the API adds the tables when it starts), then run `scripts/medtech_copy.py`.
  Adding the tables to the live database before the deploy stops the running version at its next restart (tested).
  Starting the new code locally with the live `DATABASE_URL` adds them too.
- Apify's free plan reads at most 10 profiles a run, one run at a time.
- Copied into the live database 2026-12-24 (`--create-tables`, version number left at 0014 until the deploy). The repository is public, so the data is kept
  out of it (`Assets/private/`, ignored by git); `scripts/medtech_copy.py` copies it into the live database.

Code: `services/medtech.py`, `api/medtech.py`, `models.MedtechPerson` / `MedtechOrg` / `MedtechLink`, migration
`0015_maryland_medtech`, `scripts/medtech_copy.py`, `tests/test_medtech.py`. Frontend: `pages/MarylandMedTech.tsx`,
`pages/MedtechForms.tsx`, `lib/medtech.ts`, menu entries in `Layout.tsx` and `CommandPalette.tsx`.

## 53. Claude (paid): web research, reading pictures, AI picture prompts and checks; spend tracker and monthly limit (2026-12-23) 👀
The client bought a Claude API key ($20 prepaid test credit). Owner's priority: searching and reading pictures and
picture prompts first; rewriting the news with Claude is optional (not done: the writer stays on the free AI).
- **Settings > Claude (paid):** set up or not; this month's and today's **estimated** spend (list prices, web search
  $0.01 each) by feature, against a **monthly limit** (default $20, editable). When it is used up, every Claude
  button greys out with the reason and the app carries on with the free AI. Model choice (Opus 5.5 default, most
  accurate; Sonnet 5.5 about half the price; Haiku 5.5 cheapest), Test Claude, the latest calls with links to their
  drafts. The Claude Console has the official bill (a normal API key can't read usage; that needs an Admin key).
- **What Claude may do** (Settings > Claude, a switch each, all on until switched off): Web research, Read the
  pictures, Write picture descriptions, Check new AI pictures. A switched-off feature's button stays greyed out on the
  Review page / picture dialog with the reason, the server refuses it (409), and nothing is charged for it.
- **Every free-AI job can use Claude** (owner 2026-12-23: "give all features to Claude, with an off toggle"). Settings >
  Claude, "Jobs the free AI does: Claude first when on", 12 switches, **all off to start with**: Write and rewrite
  drafts, Read source articles, Fact check, Headline ideas and quick edits, Transcripts, Social pack, Funding/pitch/event
  pages, Filing and same-story checks, Workspace assistant (also reads attached pictures and scanned PDFs instead of
  Gemini), Ecosystem Map, Live Event Desk, Magazine cover. On: the router asks Claude first; when Claude fails,
  declines, gives bad JSON, is switched off or the monthly limit is used up, the free AI does the job as before. Each
  call is recorded under its switch. Switching on asks first (in-app), and says when the job also runs by itself
  (Daily Desk, scans, a live event) and so spends money unasked. The draft's model shows "claude:…". Let's Chat keeps
  its own providers. Tried: headline ideas on Claude, $0.023.
- **Model and effort** (Settings > Claude): a **default model** (Opus 5.5 / Sonnet 5.5 / Haiku 5.5) and **default
  effort** (Automatic = each job's own: low for reading and sorting, medium for writing and research; or Low, Medium,
  High, Extra high, Max), and on every feature its own **Model** and **Effort** picker ("default" follows the
  defaults). More effort is more careful but slower and costs more output tokens. Haiku gets no server-side fallback.
- **Review > Claude (paid) card:**
  - **Research the web:** Claude searches the story (up to 4 searches, Maryland location) and reads up to 4 pages: the
    same news elsewhere, the organization's and program's own pages, what happens next. Notes: one fact per line with
    its page. They join the draft's **sources** ("Claude web research"; research again replaces them), so Rewrite with
    AI works them in and the fact check knows them; the text isn't changed on its own. About 1–2 minutes, $0.25–0.50
    with Opus.
  - **Read the pictures:** Claude reads up to 4 of the story's photos, flyers and uploads (not the news card, AI
    pictures, stock, portraits or logos): all their text, what each shows (becomes the picture's alt text), and the
    facts they state (dates, prices, places). Text and facts join the sources ("Claude read the pictures"). ~1 cent.
- **New AI picture:** **Write it with Claude** writes the description from the story and up to 3 of its real photos, in
  the house style (no real faces, logos, names or words). **Check the picture with Claude** (on by default, kept per
  browser): after FLUX draws it, Claude looks for real-looking faces, logos, stray or misspelled words, broken hands;
  with a problem it is drawn once more from Claude's corrected description (one more Cloudflare picture) and the
  first try is dropped. The picture's tip says what Claude found. 1–3 cents.
- Research uses the basic web tools (web_search_20250305 / web_fetch_20250910): they return the page behind each
  sentence and used ~30% fewer tokens than the newer dynamic-filtering tools in a test. A refusal is re-run on a
  fallback model (server-side fallbacks, Opus/Sonnet). Paused server-tool turns are resumed (at most 4 times).
- Tried with the real key on a scratch database (TEDCO Builder Fund draft): research 47 facts from 19 pages ($0.45),
  and it flagged that the draft's "underrepresented founders" doesn't match TEDCO's rule (economic disadvantage);
  picture reading copied a news card's text exactly ($0.011); picture prompt ($0.012); a picture with words on it
  failed the check with a corrected description ($0.012).

Code: `services/claude.py` (`SWITCHES`, `TASK_SWITCH`, `task_wants_claude`, `complete_task`, `read_file`),
`llm/router.LLMRouter._try_claude`, `llm/vision.read`, `models.ClaudeUsage` + migration `0014_claude_usage`, `config.anthropic_api_key` /
`claude_model`, `api/settings` (`/claude`, `/claude/test`), `api/articles` (`/claude/research`, `/claude/read-pictures`,
`/claude/picture-prompt`, picture check in `/images/generate`), `schemas.ImageGenerateIn.check`, requirements
`anthropic==2.24.0`; `tests/test_claude.py` (8 new). Frontend: `components/ClaudeCard.tsx` (Settings),
`components/ClaudeTools.tsx` (Review), `lib/claude.ts`, `lib/useSeconds.ts`, `Review.tsx` (picture dialog, picker
tips, source labels), `types.ts`, `api.ts`. On Render: add `ANTHROPIC_API_KEY` to the environment (not done yet).

## 62. User accounts: master admin, admin, user (2026-12-29) 👀
- **Master admin:** sees and manages everyone. The `ADMIN_EMAIL` / `ADMIN_PASSWORD` account on the server is always one
  (not in the database, can't be locked out or edited in the app); it can make more.
- **Admin:** everything in the newsroom plus **Users** (admins and users). Never learns that a master admin exists: not
  listed, "User not found" by number, a neutral message for a master's email, and their address is left out of drafts
  (photo rights, overrides).
- **User:** everything in the newsroom, no Users page.
- **Users page** (Setup): add, edit, new password, switch off (signed out at once), delete. **My account** (bottom of the
  menu): change your own password, which signs out your other devices.
- **Emails (Resend):** add someone with an **invite** (they choose their own password; link works once, 7 days), or email
  a password link from the list; **Forgot your password?** on the sign-in page (once, 1 hour; the answer never says
  whether the account exists). 🔑 Needs `RESEND_API_KEY`, `EMAIL_FROM` (domain verified in Resend) and `APP_URL` on
  Render. Without them everything works as before, with passwords set by hand. Not for the main account.
  Code: `services/mail.py`, `pages/SetPassword.tsx`.
- The deploy runs migrations `0016_users` and `0017_article_views` (one new table each). People signed in now stay signed in.

Code: `app/auth.py` (`require_user` for the newsroom, `require_manager` for admins), `api/accounts.py`, `models.User`,
`tests/test_users.py`. Frontend: `pages/Users.tsx`, `components/AccountMenu.tsx`, `components/Dialog.tsx`, `lib/users.ts`.

## 63. Checked tab: drafts somebody opened, and who opened them (2026-12-29) 👀
- Opening a story on its review page moves the draft from **In review** to **Checked** (every review page). It can still be
  approved or rejected; **Mark as not checked** puts it back, and so does Move back to review.
- Cards say who opened a story. On the story, **Opened by** lists everyone with the time; admins also see who has not.
- A master admin's visits are invisible to admins and users: for them the draft stays In review.
- Dashboard, menu numbers and organization cards still count every draft waiting (In review + Checked); their links show
  both.

Code: `services/article_views.py`, `models.ArticleView`, `api/articles` (`/views`, `/uncheck`, `checked=yes|no`),
`tests/test_article_views.py`; frontend `components/OpenedBy.tsx`, `pages/Queue.tsx`.

## 64. MedTech list: how much news so far (2026-12-29) 👀
- Every leader and organization shows how many stories were written so far from its own pages, on the Maryland MedTech
  page and in the Source list window. Hover (or press) the number: **In review**, **Checked** and **All**, each with its
  stories; press one to open it. All includes approved, published and rejected.
- A leader's number counts the leader's own posts, not the organization's. One story from a page and a post counts once.
  Organizations read by the Potomac24 list (TEDCO ...) show their Potomac24 stories. Deleted stories don't count.

Code: `services/medtech_news.news_by_owner`, `GET /api/medtech/news`, `tests/test_medtech_news.py`; frontend
`components/NewsCount.tsx`.

## 65. Send to WordPress: approved stories become drafts on potomac24.com (2026-12-29) 👀
- **Posts > News AI Post** on potomac24.com lists the stories that came from NewsAI (plugin **Potomac24 AI Posts**).
- **Send to WordPress** on an approved story saves it there as a draft: headline, text (as blocks), pictures with
  captions, categories, tags and the short description. Nothing goes automatically and nothing is published from NewsAI.
- A story goes once. If its post is still in WordPress, nothing is changed there; move the post to the Trash to send a
  new version (**Send again**). **Open in WordPress** opens the draft.
- Open check warnings are asked about first and recorded, as for Mark as published. A picture that can't be loaded or a
  category the site doesn't have is reported, and the rest still goes.
- The placement categories (Highlights, Lead-2nd, Lead-3rd ...) are chosen in WordPress.
- 🔑 Setup: install the plugin (0.2.0 or newer) in WordPress, make a key under **Settings > NewsAI connection**, save it on
  Render as `WORDPRESS_AI_KEY`. The key can only add drafts. Until then the button is off and says why.
- The deploy runs migration `0018_wordpress_draft` (one new column).

Code: `services/wordpress_send.py`, `POST /api/articles/{id}/wordpress`, `tests/test_wordpress_send.py`; frontend
`Review.tsx` (`WordPressButton`); plugin `wordpress/potomac24-ai-posts` (zip the folder to upload it).

## 66. General News follows the client's brief, and the Regional brief (2026-12-30) 👀
The client sent a research brief: startups, funding, universities, business leaders, campus and business events, technology
and economic development in MD, VA, DC and PA, with a report in six sections (A-F).
- **Sources:** 94 instead of 40. New: university newsrooms, business media and chambers, government, funding organizations,
  and 19 free news searches for universities and funders whose own sites refuse the app (Johns Hopkins, Georgetown, GWU,
  Penn, Pitt, VIPC ...). What the Potomac24 list reads (TEDCO, UMBC, Maryland Commerce ...) is not read twice.
- **Only stories that fit are written.** The AI judges each new item once: topic, state of the story (not of the outlet),
  importance 1-5, and whether it repeats another story. Crime, weather, sports and general politics are left out.
- **Order:** the last 24 hours first, then importance. Room left under the 15 drafts goes to important stories of the
  seven days before.
- **Regional brief** (button on General News Review): sections A-F with source links, on a button press, also as a Word
  document. Events and funding come from the Events, Funding and Pitch competitions pages; unknown fields say "Not
  stated". Figures the source doesn't contain are flagged, people it doesn't name are dropped, and an older story from an
  earlier brief is not repeated.
- **Events / Funding / Pitch competitions > Find new** also search Fairfax, Richmond, Pittsburgh, startup events in DC and
  Philadelphia, accelerators, university competitions and demo days.
- The three prompts can be edited in Settings. Still by hand: General News is not read automatically (owner, 2026-12-12).
- Not covered: LinkedIn posts of founders (Apify credit), and sites that refuse the app (Technical.ly, bizjournals,
  Virginia Business, The Daily Record).

Code: `services/general_news.py` (`keep_relevant`, `choose`), `services/general_brief.py`, `api/general_brief.py`,
`data/general_news_sources.json`, `tests/test_general_brief.py`; frontend `pages/RegionalBrief.tsx`. No migration.

## 67. A source's other photos under the main picture, and picture placing fixed (2026-12-31) 👀
- **Several photos in the source:** a new draft shows them under the main picture, two side by side (up to 12 per page;
  no logos, ads or stock photos). One photo: as before. Older drafts: **Photos from the source** on the Review page.
- **Moving:** drag, up / down, **Move to…** (a list of places), or the star: main picture and placed picture change
  places. Dropping a picture on the main one does the same. Dragging near the window's edge scrolls the page.
- **Fixed:** a picture placed while a slow tool ran (image search, AI picture, rewrite) was lost; a picture chosen as the
  main one also stayed in the story, so it showed twice.
- **Rights:** one question for all photos of the same owner.
- **WordPress:** pictures next to each other become a gallery block. No plugin update needed.
- **Where each fact came from** moved to the Check tab, under the sources.
- The deploy runs migration `0019_source_pictures` (one new column).

Code: `services/source_photos.py`, `POST /api/articles/{id}/images/source`, `tests/test_source_photos.py`; frontend
`StoryBody.tsx`, `lib/bodyImages.ts`.

## 68. The app looks like potomac24.com and the partner portal (2026-12-31) 👀
- **Type:** Merriweather headlines, Merriweather Sans body text, Roboto Condensed menus, buttons and labels.
- **Colours:** white page, black text and rules, the site blue (#5280a0 buttons, a darker #3d6884 for links and icons).
  Dark is the site's dark mode. Leaf stays, with the same type. The left menu is light (owner: black looked bad).
- **Claude theme:** the older look as a choice (cup icon, or Settings > Appearance): ivory, clay, its fonts, rounded corners.
- **Shapes:** square corners, blue-dot section titles, a black line under the top bar.
- **Amber = needs a look.** The old orange was both the brand colour and the warning colour; warnings now have their own.
- Not changed: the pictures the app makes (news cards, social pack) and the magazine's own styles.
- New in `index.css`: `--c-accent-fill` (what `bg-accent` paints), `--c-warning`, `--c-rule`, `font-condensed`, `kicker`,
  `block-heading`. In components: `BlockHeading` for a card's title, `Eyebrow` for the small label above a page title.

Code: `frontend/src/index.css`, `components/ui.tsx`, `components/Layout.tsx`, `lib/theme.ts`, `index.html`. No API change.
