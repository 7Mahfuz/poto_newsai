# AI Editorial Workspace and voice recorders: what we can do (7 Dec 2026)

The Potomac24 team asked for two things:

1. **An AI editorial workspace**: one place per event or interview to chat with the AI, attach event documents, transcribe long audio and video, and develop the article, all saved.
2. **Voice recorder integration**: recordings from events and interviews should arrive in NewsAI by themselves, without manual uploads. Also: recording inside the Potomac24 mobile app.

**Short answer: both are possible.** About a third of it already exists in NewsAI today. The rest can start on free services. Paid services are needed only for reliable speaker names on long recordings, and for storing large audio and video files.

Status: ✅ already in NewsAI · 🆕 new work · 💲 needs a paid service to work well · ⏳ needs an answer from the client

> **Build status, 7 Dec 2026:** the free parts (steps 0, 1, 2, 3 and 5 below) are built and tested on a local copy. They are not deployed yet. The paid transcription option (step 4), file storage for the original audio and video, and recording inside the mobile app are still waiting on the questions at the end. See "What is built" for details.

---

## The short version

| What they asked for | Today in NewsAI | What we add | |
|---|---|---|---|
| ChatGPT-style chat, one conversation per event / interview / project | AI edits of a transcript ("make it shorter"), no chat | A **Workspace** page: list of conversations, chat, and a side panel with everything attached | 🆕 |
| Attach Word, PDF, JPG, PNG, TXT and similar files to a chat | Word (.docx), .txt, .vtt, .srt and photos on *From transcript* | PDF, Excel, PowerPoint; pictures are **read** by the AI (agendas, slides, name badges) | 🆕 |
| Several audio / video files, recordings of several hours | Live recording of any length (sent in 5-minute parts); uploaded files up to 19 MB, audio only | Upload many files at once, **video included**, hours long. NewsAI takes out the sound, cuts it into parts, transcribes them and joins the text | 🆕 |
| Send the transcript into the same chat, keeping the event information | Transcripts are saved, but on their own | A transcript made in a conversation stays in it, next to the agenda and speaker profiles | 🆕 |
| Speaker identification, quotes, analysis, article writing in our format, revisions | Article writing with originality and fact checks (*From transcript*), up to about 80 minutes of talk | Named speakers (from the agenda and the recording), a quote list with times, articles in the house format, revisions in the chat. Long events (3+ hours) supported | 🆕 💲 for reliable speaker names |
| Save chats, files, transcripts and drafts | Transcripts and drafts are saved | Everything in a conversation is saved and can be reopened any time | 🆕 ⏳ file storage |
| Start on free APIs, upgrade if needed | Free Groq Whisper + Gemini already in use | Same free services first; a switch to paid transcription when the team wants it | ✅ / 💲 |
| Recorders send recordings to NewsAI automatically | No | A **recordings inbox**, with several ways in (see part 2) | 🆕 ⏳ which recorder |
| Recording in the Potomac24 mobile app | Recording works in a browser, also on a phone | Depends on who builds the app (see part 2) | ⏳ |

---

## Part 1: the AI editorial workspace

### What the editor sees

A new **Workspace** page, laid out like ChatGPT:

- **Left:** the list of conversations: "TEDCO pitch night, 12 Dec", "Interview: Jane Doe, UMBC". Search, newest first.
- **Middle:** the chat. Drop files into it or attach them with the paper-clip button. Buttons for common jobs: *Transcribe*, *Find speakers*, *Pull quotes*, *Write article*.
- **Right:** everything attached to this conversation: event details (title, host, date, place), documents, recordings and transcripts, article drafts. Each item can be opened, renamed or removed, and switched on or off for the AI ("don't use this old agenda").

### How a typical event works

1. Create a conversation "TEDCO pitch night". Attach the agenda (PDF), speaker bios (Word) and a photo of the panel slide.
2. Upload the 3-hour video. NewsAI shows progress per part ("part 7 of 18 transcribed"). The text appears in the conversation as it is ready.
3. Ask: *"Who are the speakers?"* The AI matches the voices to the names in the agenda: "Speaker 2 is Troy LeMaile-Stovall (he introduces himself at 0:04:12)." The editor confirms or fixes the names once, and they are used everywhere after that.
4. Ask: *"Give me the 10 strongest quotes about funding."* The AI lists them word for word, with speaker and time, so they can be checked against the recording.
5. Press **Write article**. The draft follows the Potomac24 format, goes through the usual originality and fact checks, and is saved in the conversation and in the **Review queue**.
6. Ask for changes in the chat: *"Shorter intro, lead with the winner."* Each change is kept as a new version, so the earlier one is never lost.
7. Come back next week. The whole conversation is there, and new material can be added.

### Files the AI can read

| File | How |
|---|---|
| Word (.docx), TXT, Markdown, subtitle files (.vtt, .srt) | Text read on the server (already done for *From transcript*) |
| PDF | Text read on the server; scanned PDFs are read by the AI as pictures |
| Excel (.xlsx), CSV | Read as tables (attendee lists, panel line-ups) |
| PowerPoint (.pptx) | Slide text and speaker notes |
| JPG, PNG, WebP | The AI looks at the picture: agendas, slides, badges, flyers. The photo can also be used in the article |
| Audio (MP3, M4A, WAV, WebM, OGG, FLAC) and video (MP4, MOV, WebM) | Transcribed (see below) |

### Long audio and video

**How it works on free services:**
- The browser takes the sound out of a video, turns it into a small speech-quality file, and cuts it into parts of about 10 minutes. Live recording already works this way. Nothing large is uploaded, and our small server doesn't have to process video.
- Each part is transcribed by Groq Whisper (Gemini if Groq is busy). The parts are joined into one transcript, with times.
- If the tab is closed or the connection drops, the parts already done are kept, and the rest continue later.

**Limits on the free plan:**
- Groq's free plan transcribes about **8 hours of audio a day** (and 2 hours in any one hour). That is enough for most weeks. A long event day may need to wait until the next day, or use the paid option.
- Whisper writes words, not speakers. On the free plan the AI labels speakers part by part and then matches them across parts using the agenda. That works well for interviews and panels with clear introductions. With many similar voices it can make mistakes, which the editor fixes once.

**Paid upgrade (recommended for events with many speakers) 💲:** a transcription service built for long recordings, such as **AssemblyAI** or **Deepgram**:
- takes the whole file at once (hours long, no cutting), and labels speakers the same way from start to end;
- costs about **$0.15–$0.35 per hour of audio**, speaker labels included or a few cents more;
- comes with free starting credit: AssemblyAI gives $50 (roughly 150+ hours), Deepgram gives $200. This is enough to test properly before paying anything.
- needs the file in cloud storage first (see *Storage*), because a 3-hour video is too big to send through our server.

### Storage ⏳

Today the app keeps text in the database and uploaded photos in the database too. That is fine for small photos, but not for documents, audio and video (the free database has about 500 MB in total).

**What we suggest:**
- **Text** (chats, transcripts, drafts, text taken from documents): in the database, as now. It is small: a 3-hour transcript is about 200 KB.
- **Files** (documents, pictures, audio, video): in **Cloudflare R2**. 10 GB is free, and downloads are free. After that it costs about $0.015 per GB a month. Supabase Storage's free plan only takes files up to 50 MB, which is too small for recordings.
- **How long to keep audio and video:** we suggest 90 days after the article is published, then delete them automatically, keeping the transcript. Documents and pictures are kept.

### AI chat: which AI

- The chat uses the same AI services NewsAI already uses (our own Gemini connection first, then Gemini, then Groq). No new account is needed to start.
- A 3-hour transcript plus documents is about 50,000–80,000 words of material. Gemini can read all of it at once. When a conversation gets bigger than that, NewsAI sends the AI only the parts that matter for the question.
- **Free plans have daily limits.** On busy days the chat may say "the AI is busy, try again in a minute". A paid Gemini key removes this; for this kind of use it costs a few dollars a month.

**Note:** Google's free plan may use what is sent to it to improve its products; the paid plan doesn't. For unpublished interviews or confidential material, the team may prefer the paid plan.

---

## Part 2: voice recorders and the mobile app

### The common piece: a recordings inbox

All the options below send recordings to one place: a **Recordings inbox** in the workspace.
- A recording arrives, and NewsAI starts transcribing it straight away.
- The editor sees "New: *Interview Jane Doe*, 42 min, transcribed", and moves it into a conversation (or starts a new one) with one click.
- Each recorder or phone gets its own secret key, so it can only add recordings and can be switched off at any time.

### Ways in, by type of recorder

| Recorder | How it gets to NewsAI | Automatic? | Notes |
|---|---|---|---|
| **AI recorders with an app and cloud** (Plaud, Otter, Fireflies and similar) | Through **Zapier**: "new recording" in their app → saved to the NewsAI Google Drive folder (free) or sent straight to NewsAI (needs a paid Zapier plan) | ✅ Yes | Plaud, Otter and Fireflies all have Zapier connections. Zapier's free plan allows about 100 transfers a month, but its "send to a web address" step (Webhooks) is paid only, so the free route goes through the Drive folder. Plaud also has its own developer platform; we'd have to ask them for access. Some send only their own transcript, not the audio; in that case NewsAI uses their text |
| **Phones** (iPhone Voice Memos, Android recorder, any recording app) | Save or share into a **Google Drive or Dropbox folder** ("NewsAI inbox"). NewsAI checks the folder every few minutes | ✅ After the one tap to save | Works with almost any app. The folder can be shared with the whole team |
| **Any device that can send email** | Email the recording to a NewsAI address | ✅ | Only for short recordings (email attachments are limited to about 25 MB). NewsAI already reads a newsletter mailbox, so this reuses that |
| **Classic recorders** (Sony, Zoom, Tascam, Olympus) | Plug in with a cable or SD card, drag the files into the workspace (many at once) | ❌ One drag per event | These devices have no internet or app connection, so there is nothing to connect to. Some can send to a phone app first, which then works like the phone row |

### Recording in the Potomac24 mobile app ⏳

**Option A: built into the Potomac24 app (best).** A native app keeps recording when the screen is locked or the reporter switches apps, and can upload parts while recording, retrying when the signal returns. For a 3-hour event this is the reliable choice. Whoever builds the app adds a *Record* screen that sends parts to the NewsAI inbox (we provide the connection and its documentation). Recordings then show up on the editorial dashboard during the event.

**Option B: NewsAI on the phone, without app changes.** The Record page can be added to a phone's home screen and works like an app. The catch: **iPhones stop recording when the screen locks or another app is opened.** It is fine for an interview with the phone on the table, but not reliable for long events. Android handles it better.

**Our suggestion:** start with Option B and the Drive folder (no app changes needed, available quickly). Add Option A when the mobile app team is ready.

---

## Can it all be free?

**Almost all of it, with limits.** If the budget is zero:

| Part | Free? | The catch |
|---|---|---|
| Workspace, chat, saved history | ✅ | Free AI plans have daily limits: on busy days, "try again in a minute". Google's free plan may use the material to improve its products |
| Reading Word, PDF, Excel, PowerPoint, TXT | ✅ | Done on our own server; no AI service needed |
| Reading pictures (agendas, slides, badges) | ✅ | Gemini's free plan; counts toward the daily limit |
| Long audio and video | ✅ | About 8 hours of audio a day on Groq's free plan. More than that waits until the next day |
| Speaker names | ✅ mostly | The AI matches voices to the agenda. Good for interviews and clear panels; mistakes are possible with many similar voices |
| Quotes, analysis, articles, revisions | ✅ | Same daily limits as the chat |
| Storage | ✅ if we keep only text | Transcripts, chats, drafts and the text of documents fit in the free database. Keep original audio and video on the reporter's computer or a shared Drive folder instead of in NewsAI |
| Recorders (Plaud, Otter) and phones | ✅ | Through a free Google Drive folder. Zapier's free plan is about 100 transfers a month |
| Classic recorders | ✅ | Drag the files in by hand |
| Recording on a phone | ✅ | The NewsAI page on the phone. iPhones stop when the screen locks |
| Recording inside the Potomac24 app | ✅ in API costs | The app team's work. App store accounts cost money if the app doesn't exist yet |

**What is worth paying for later, if the free version isn't enough:**
- **Speaker names on long events with many speakers:** AssemblyAI or Deepgram, about $0.15–0.35 per audio hour. Their free starting credit ($50 / $200) lets the team try it for months at no cost.
- **Keeping audio and video in NewsAI:** Cloudflare R2. The first 10 GB is free, but Cloudflare asks for a payment card to switch it on.
- **No daily limits, and nothing used for training:** a paid Gemini key, a few dollars a month.
- **Direct recorder connection without the Drive folder:** a paid Zapier plan.

---

## Order of work

| Step | What | Uses | Size | Status |
|---|---|---|---|---|
| 0 | Switch the AI model setting: Google now sends `gemini-2.5-flash` to a lighter model (since 1 Dec 2026). Pick the current model and check article quality | — | Small | ✅ `gemini-3.8-flash` |
| 1 | **Workspace:** conversations, chat, attachments (Word, PDF, TXT, pictures), event details, saved history, "send to chat" for existing transcripts, *Write article* and revisions | Free AI (only the text is stored) | Large | ✅ |
| 2 | **Long audio and video:** many files at once, video, hours long, cutting and joining, resume after closing, times in the transcript | Free Groq / Gemini | Medium | ✅ |
| 3 | **Speakers and quotes:** name speakers from the agenda, quote list with times, long events in *Write article* | Free; better with step 4 | Medium | ✅ |
| 4 | **Paid transcription option** (AssemblyAI or Deepgram) for long recordings with many speakers, switched on in Settings | 💲 about $0.15–0.35 per audio hour | Small–medium | ⏳ |
| 5 | **Recordings inbox**: a Google Drive folder, an email folder, and an API key for apps and recorder services | Free (Google Drive, an email account; Zapier only on a paid plan) | Medium | ✅ (Drive, email, API key) |
| 6 | **Mobile app recording** (Option A) | Depends on the app team | Depends | ⏳ |

Steps 0–3 and 5 are built (not deployed yet). Steps 4 and 6 wait on the answers below.

---

## What is built (7 Dec 2026)

**Workspace page** (menu: *Workspace*)
- A list of conversations (search, archive), one per event, interview or project. A new workspace takes the event's name once you fill in the event details.
- **Event details** (event, host, date, place, a brief for the AI) and **Speakers** (name, role, and the transcript label such as "Speaker 2"). *Find with AI* suggests speakers from the agenda and the introductions, with the evidence. *Put names into transcripts* swaps the labels for the names.
- **Materials:** PDF (scanned ones are read by the AI), Word, PowerPoint, Excel, CSV, web pages, text, subtitles (VTT/SRT), and pictures (JPG, PNG, WebP, GIF, HEIC). The AI reads what is in a picture. You can also paste text or bring in a transcript saved on *Record & transcribe*. Each item can be switched off so the AI skips it.
- **Audio and video of any length**, several at a time. The browser takes the sound out and cuts it into 10-minute parts, and each part is transcribed as it is sent. Progress is saved after every part, so if the tab closes or the free limit runs out, choosing the same file again carries on where it stopped. *Stop & keep* keeps what is done. The transcript has times ([0:42:10]). With *Label who is speaking* on, the AI marks speaker changes; it's slower and uses more of the free limit. Whisper sometimes "hears" words like "Thank you." in music, applause or silence, and those are removed.
- **Chat** about everything attached. Answers cite the material (M1, M2…) and transcript times. When there is more material than the AI can read at once (about 300,000 characters, roughly 5 hours of talk), it reads the parts that best match the question and says so.
- **Pull quotes:** each quote is checked against the transcript and marked *word for word*, *close*, or *check the recording*, with the time and the speaker.
- **Write article** in the house style, with a choice of tone. It runs in the background (about a minute) and the draft goes to the Review queue as usual. **Revise** it from the chat in your own words. Every change can be undone.

**Recordings inbox** (*Workspace → Recordings inbox*)
- Recordings arrive by themselves and are transcribed straight away (long files are cut on the server with ffmpeg). You can read each one and move it into a workspace, new or existing.
- Ways in: a **Google Drive folder** (any recorder app that saves to Drive), an **email folder** (any recorder that can email its files), and **API keys** for apps and services. The keys are made in the app, shown once and can be revoked. Drive and email are checked about once an hour, or when someone presses *Check now*.

**Tested:** 256 backend tests and 24 frontend tests pass. On a local copy with the real free AI keys, a full event was run through in the browser:
- an agenda and a 1-minute speech, then a 26-minute video (cut into 3 parts in the browser and transcribed in about 30 seconds);
- chat with citations, speaker suggestions, quotes (both exact);
- an article (56 seconds), a revision and undo;
- an API key and a recording sent to it, then moved into the workspace.

**Limits on the free services:**
- Groq transcribes about 2 hours of audio in any hour and about 8 hours a day. Past that, a recording pauses with a clear message and carries on later.
- Gemini, which labels speakers, is sometimes "busy". The recording is then transcribed without labels, and a note on it says so.
- The first Gemini key in `GEMINI_API_KEYS` has no free tier, so the app skips it.

**Setup when deploying:**
1. Database migration `0008_workspace` has already been run on the live database (7 Dec 2026). A redeploy installs `pypdf` and `ffmpeg` (Dockerfile).
2. On Render, set `GEMINI_MODEL=gemini-3.8-flash` (Environment tab), or delete the setting there so the new default is used.
3. Optional, Drive folder: create a Google service account, share the folder with it, then set `DRIVE_INBOX_FOLDER_ID` and `DRIVE_SERVICE_ACCOUNT_JSON`.
4. Optional, email: set `RECORDINGS_IMAP_*`. Without them it uses the newsletter mailbox and the `RECORDINGS_IMAP_FOLDER` folder.
5. Nothing else to schedule: when Drive or email is set up, the API checks them every hour while it is awake. Opening the inbox also checks right away. (The free Render service sleeps when nobody uses it, so a recording dropped in Drive at night shows up the next time someone opens NewsAI.)

---

## Questions for the Potomac24 team

1. **Storage:** OK to use Cloudflare R2 for documents, audio and video (10 GB free, then about $0.015 per GB a month)? How long should recordings be kept: 90 days after publishing, or forever?
2. **Budget:** is about $0.15–0.35 per hour of audio OK for reliable speaker names on long events? How many hours of recording a week do you expect?
3. **Recorders:** which recorder do you use or plan to buy (Plaud, Otter, a phone, a Sony/Zoom recorder)? This decides which connection we build first.
4. **Mobile app:** does the Potomac24 app exist today? Who builds it, and how (iPhone and Android native, Flutter, React Native, a website in an app)? (This is the same question as in the submissions plan.)
5. **House format:** please send 3–5 articles you consider the right style, and any style guide (headline length, how to quote, sign-off). The AI will write to it.
6. **Who uses it:** should every team member see every conversation, or only their own? (This connects to the *Team tasks* plan, which adds personal logins.)
7. **Confidential material:** are some interviews off the record or under embargo? If yes, we recommend paid AI plans, which don't use the material for training.

---

## Technical notes (for developers)

- **Reuse:** `services/llm/speech.py` (Groq Whisper → Gemini), `services/recordings.py` (master corrections, polish), `lib/recorder.ts` (part-by-part upload queue), `services/transcript.py` (`docx_text`, `split_parts`, `draft_from_transcript`), the writer chain and draft jobs.
- **New tables (one migration):** `workspaces` (conversation: title, event details, pinned speaker names), `workspace_messages` (role, content, model, attached item ids), `workspace_items` (kind: file | transcript | draft; storage key, mime, size, extracted text, enabled flag), `inbox_recordings`, `ingest_tokens` (hashed per-device keys). Recordings link to a workspace with a nullable FK.
- **Long media in the browser:** ffmpeg.wasm (or WebCodecs where supported) to take out the audio track as mono 16 kHz Opus at about 24–32 kbps (about 11–14 MB per hour), cut at silences close to 10 minutes, and keep parts in IndexedDB for resume. Test with a real multi-GB, 3-hour MP4 before promising a size limit. Render free (0.1 CPU, 512 MB) must never handle video.
- **Paid path:** the browser uploads to R2 with presigned multipart upload (parts of at least 5 MiB, CORS on the bucket). The provider fetches the file from a short-lived presigned GET URL, and the result comes back by webhook or polling. Our server never streams the media.
- **Limits to change:** `MAX_TRANSCRIPT_CHARS` (about 72k characters, around 80 minutes) is too small for 3-hour events. Use a fact sheet per part with more parts, or rely on Gemini's long context for the workspace writer. Gemini's own audio limit is 9.5 hours per prompt through the Files API (2 GB per file, kept 48 hours). Its newer dedicated transcribe model allows only 1 hour per request (30 minutes with speaker labels).
- **Groq free tier (whisper-large-v3-turbo):** 25 MB per file, 20 requests a minute, 7,200 audio seconds an hour and 28,800 a day. Limits are per account, so extra keys from the same account don't add capacity.
- **Ingest API:** `POST /api/ingest/recordings` (multipart audio, or JSON with `audio_url` and/or `transcript_text`), authenticated with `Authorization: Bearer <device token>`, rate-limited and size-checked. Zapier can send to it with "Webhooks by Zapier", but that is a premium app (paid Zapier plan); on the free plan, Zapier saves to the Drive folder instead. Drive watching uses a service account with the folder shared to it, polling `changes.list`.
- **Gemini model:** since 1 Dec 2026 requests to `gemini-2.5-flash` are routed to `gemini-3.5-flash-lite`. Set `GEMINI_MODEL` on Render explicitly, and re-run the originality and fact-check tests against the new model.

Sources checked 7 Dec 2026: [Groq rate limits](https://console.groq.com/docs/rate-limits), [Groq speech to text](https://console.groq.com/docs/speech-to-text), [Gemini audio](https://ai.google.dev/gemini-api/docs/audio), [Gemini Files API](https://ai.google.dev/gemini-api/docs/files), [Gemini 2.5 Flash model page](https://ai.google.dev/gemini-api/docs/models/gemini-2.5-flash), [Gemini release notes](https://ai.google.dev/gemini-api/docs/changelog), [AssemblyAI pricing](https://www.assemblyai.com/docs/pricing), [Deepgram pricing](https://deepgram.com/pricing), [Supabase file limits](https://supabase.com/docs/guides/storage/uploads/file-limits), [Cloudflare R2 limits](https://developers.cloudflare.com/r2/platform/limits/), [Plaud on Zapier](https://zapier.com/apps/plaud/integrations), [Plaud developer platform](https://in.plaud.ai/pages/developer-platform), [Otter on Zapier](https://zapier.com/apps/otterai/integrations/ai), [Fireflies on Zapier](https://zapier.com/apps/fireflies/integrations/webhook). Prices and free limits change; check again before building steps 4 and 5.
