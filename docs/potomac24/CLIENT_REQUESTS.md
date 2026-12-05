# Potomac24 client requests (5 Dec 2026): plan

What the Potomac24 team asked for, what NewsAI can already do, and what we'll build. Written in plain words so anyone on the team can follow it.

Status: ✅ done · 🔨 being built · ⏳ waiting for an answer from the client · 📋 planned

---

## The short version

| # | What they asked for | Where it will live in the app | Status |
|---|---|---|---|
| 1 | Regional **funding** (grants, loans, investment programs) with apply link, details and pictures | New menu: **Funding** | ✅ (tested locally, not deployed) |
| 2 | Regional **pitch competitions** with apply link and pictures | New menu: **Pitch competitions** | ✅ (tested locally, not deployed) |
| 3 | **Partner submission portal**: partners send event news, pictures, Word or PDF files | New menu: **Submissions** + a public form | ⏳ |
| 4 | **General submission**: anyone sends a press release or story (files, or typed in a box) | Same **Submissions** menu and form | ⏳ |
| 5 | **Team operations**: assign tasks, follow the team's work, share files and pictures | New menu: **Team tasks** | ⏳ |
| 6 | AI-assisted publishing, more event coverage | Already in the app (see below) | ✅ |
| 7 | **Searchable archive** sorted by institution, event, founder, industry and program | New menu: **Archive** | 📋 |

**Order:** 1 + 2 first (no decisions needed), then 7, then 3 + 4, then 5.

The new menus get their own group in the sidebar, **Community**, so the existing news-desk menus stay as they are.

---

## 1 + 2. Funding and pitch competitions ✅

**Before you deploy:** a redeploy runs database migration `0006_opportunities`, which adds one new table. No existing data changes and no new settings are needed.

**How to use it (for the team):**
- Sidebar → **Community** → **Funding** or **Pitch competitions**.
- **Add from a link**: paste the page, press *Read the page*, check the filled-in form, then save. If the site blocks reading, press *Fill in by hand instead*. The link is kept.
- **Find new**: checks up to 10 new links each time (about 30–60 seconds). What it finds waits in **To review**. Press **Approve** for real ones and **Hide** for the rest. Hidden and deleted links are never suggested again. If it says "more are waiting", press it again.
- The **Live / To review / Hidden** tabs, search, *Hide closed* and **CSV** (a spreadsheet of what's on screen).
- The AI instructions can be edited under Settings → Prompts → *Funding & pitch reader*.
- **Write story** (on a Live card): the AI writes a news story from that card and it lands in the **Review queue** as a draft. Tick the box on several Live cards to write one **roundup** instead ("two Maryland startup deadlines this month"), soonest deadline first. It runs in the background (about a minute); the Review queue shows progress. A card with a story shows a link to it.
  - Only **Live, still-open** cards can be used, so a story only uses details an editor checked and never sends readers to a closed program.
  - The story uses only what is on the card (no new AI reading of the page), then goes through the usual wording and fact checks. A picture you uploaded to the card is used first; a picture from the program's page is offered but not chosen automatically.
  - The writer's instructions are under Settings → Prompts → *Funding & pitch story writer*.

**What testing showed:** the AI is strict. In a live search of 10 news links it kept 0–2 and threw out winner announcements and general news. Expect "Add from a link" with real program pages to be the main way in, and "Find new" to catch extras.

Code: `backend/app/services/opportunities.py`, `backend/app/api/opportunities.py`, `frontend/src/pages/Opportunities.tsx`, `frontend/src/pages/OpportunityDialog.tsx`, `frontend/src/lib/opportunities.ts`. API: `/api/opportunities` (list, add, edit, delete), `/preview`, `/discover`.

### The plan, as built

**What the editor sees:** two new pages, *Funding* and *Pitch competitions*. Each one is a list of cards. A card shows:

- the picture
- the name and who runs it (for example "TEDCO Builder Fund")
- how much money or what prize
- the **deadline**, in plain words: "Closes in 6 days", "Closed"
- the region (MD, DC, VA, PA)
- a big **Apply** button that opens the application page

**How opportunities get in:**

1. **Add from a link.** Paste the page of a grant or competition. NewsAI reads the page and the AI fills in the name, amount, deadline, who can apply and the apply link. The editor checks it and saves it.
2. **Find new ones.** One button searches recent news and the articles NewsAI has already collected for things like "applications open", "grant", "pitch competition" in our region. What it finds goes to a **To review** list. Nothing is shown as approved until an editor approves it.
3. **Add by hand.** A simple form for anything the team hears about directly.

**Review:** every card is *To review*, *Approved* or *Hidden*. Only approved ones count as "live". Closed ones move to the bottom automatically.

**Pictures:** the picture from the page is used, marked "from the page — check rights before publishing". The editor can upload their own picture instead.

**Export:** download the list as a spreadsheet (CSV) for newsletters or the website.

**Limits to know:**
- Some sites (TEDCO, umbc.edu) block automated readers. For those, paste the details or use "Add by hand".
- The AI never invents an amount or a deadline. If the page doesn't say it, the field stays empty and the card shows "Not stated".

---

## 3 + 4. Submissions portal ⏳

**What it will do:** a public form (no login) where partners and the public send:
- **Partner news or events:** title, text, date, pictures, Word or PDF files.
- **Press releases or stories:** typed in a box, or as Word/PDF files, with pictures.

Everything lands in a **Submissions** inbox in NewsAI. An editor can open it, read the attached files, and press **Turn into a draft**, which sends it through the usual AI writing and review.

**Protection:** spam check on the form, file size limits, only pictures/Word/PDF accepted, nothing published without an editor.

**Questions for the client before we build it:**
1. Where should the form live: on the Potomac24 website (what does the website run on, WordPress?), or as a page hosted by NewsAI with a link from the website?
2. "Web & App": does Potomac24 have a mobile app? If yes, who builds it?
3. Should partners have a login (so they can see what they sent before), or just fill in a form?
4. **File storage:** pictures and documents shouldn't be kept in the database (the free plan has about 500 MB). We suggest Supabase Storage (1 GB free, paid above that). OK?

---

## 5. Team tasks ⏳

**What it will do:**
- Each team member gets their own login: Reporter, Editor or Admin.
- A task board: *To do → In progress → Done*. Each task has who it's for, a due date, notes, and attached pictures or files.
- Tasks can be linked to a draft, an event or a submission ("Cover the TEDCO pitch night, Thursday").
- A simple overview of who is working on what, and what is late.

**Today the app has one shared admin login.** Adding real team accounts is the biggest change in this list, so it comes last.

**Questions for the client:**
1. How many people, and what does each one do?
2. Should reporters be able to approve stories, or only editors?
3. Same file-storage question as above.

---

## 6. AI-assisted publishing and event coverage ✅

Already in the app:
- **News collection and AI drafts** from the Potomac24 organizations, covered companies, news mentions, Eventbrite, calendars, newsletters and YouTube.
- **Review queue** with fact check, headline ideas, quick edits, image search, PDF export.
- **Events:** *From transcript* turns event notes, photos and transcripts into a story. *Record & transcribe* records an event and writes the transcript.

Note: the app marks a story "Published", but doesn't send it to the website yet. Sending to the website is a separate step (needs the website details from question 3.1).

---

## 7. Searchable archive 📋

**Today:** search only looks at headlines and summaries, and topics are general (Business, Technology…).

**Plan:**
- The AI tags every story with: **institution** (TEDCO, UMBC…), **event**, **founder** (people), **industry** (biotech, cyber…) and **program** (for example "Builder Fund").
- A new **Archive** page: search plus filters for each of the five, with counts ("TEDCO · 23 stories").
- Older stories get tagged once in the background.
- Optional: bring in stories already on the Potomac24 website (the covered-companies sheet has 126 links), so the archive covers past coverage too.

**Note for the client's report:** their message says the archive is "built". It isn't yet. It's planned right after Funding and Pitch competitions.

---

## Progress log

- **5 Dec 2026 (later):** **Write story** from Funding / Pitch cards → Review queue (one card = a story, several = a roundup). Tried with the live AI on a test database: both drafts passed the fact check, 0.97–0.99 originality. Also fixed AI-mangled apply links in all drafts. Backend 187 tests passed; frontend type check, lint, 17 tests and build clean. The new buttons have not been clicked through in a browser yet. Not committed or deployed.
- **5 Dec 2026:** plan written. Built 1 + 2 (Funding, Pitch competitions), with a new **Community** menu group. Checks: backend 177 tests passed; frontend type check, lint, 17 tests and build clean. Tried in a browser against a local test database, with the live AI and live web pages. Not committed or deployed yet. Next: 7 (Archive).
