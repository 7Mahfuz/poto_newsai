# Getting recordings into NewsAI: setup guide

There are four ways a recording can reach NewsAI. You only need the ones you'll use.

| Way | What the reporter does | Setup |
|---|---|---|
| 1. Upload in a Workspace | Clicks **Add files** and picks the recording | None, it already works |
| 2. API key | A phone app or recorder service sends the file to NewsAI | Make a key in the app (2 minutes) |
| 3. Google Drive folder | The recorder app saves into a shared Drive folder | Google Cloud setup, once (about 15 minutes) |
| 4. Email | The recorder emails the file to a mailbox | Mailbox details on Render (5 minutes) |

Recordings that arrive by ways 2–4 appear in **Workspace → Recordings inbox**. NewsAI transcribes them straight away. Press **Move to workspace** to work on one.

---

## 1. Upload in a Workspace

1. Open **Workspace** and pick a workspace, or make a new one.
2. Press **Add files**, or drag the files onto **Materials**.

Any length works: long files are cut into parts and transcribed one part at a time. If the tab closes halfway, choose the same file again and it carries on where it stopped.

---

## 2. API key (for apps and developers)

Use this when a developer, for example the team building the Potomac24 mobile app, or a service like Zapier (paid plan) should send recordings.

1. In NewsAI open **Workspace → Recordings inbox → Connect a recorder**.
2. Under **API key**, type who it is for (e.g. "Potomac24 app") and press **Make key**.
3. **Copy the key right away**: it is shown only once. Send it to the developer privately, not in a group chat.
4. To stop a key working, press **Revoke** next to it in the same window.

What the developer needs:

```
POST https://poto-newsai.onrender.com/api/ingest/recordings
Authorization: Bearer <the key>
Content-Type: application/json

{
  "title": "Interview with the mayor",
  "filename": "interview.m4a",
  "data_base64": "<the audio file, base64>",     // up to 25 MB; or instead:
  "audio_url": "https://link-to-the-file",       // a link NewsAI can download (any size up to 1 GB)
  "external_id": "rec-12345",                    // optional: the same id twice is not added twice
  "recorded_at": "2026-12-07T18:30:00Z"          // optional
}
```

If the app already made a transcript, it can send `"transcript_text": "..."` instead of the audio.

---

## 3. Google Drive folder

Use this when the recorder app can save or sync to Google Drive (many voice recorder apps and AI recorders can). NewsAI looks in one folder and picks up new audio and video files.

You need a Google account. These steps are on Google's websites, not in NewsAI.

### Step A: make a "robot" account for NewsAI (a service account)

1. Go to **https://console.cloud.google.com** and sign in.
2. At the top, pick a project or press **New project** (name it e.g. "NewsAI"), then select it.
3. In the search bar type **Google Drive API**, open it and press **Enable**.
4. Open the menu ☰ → **IAM & Admin** → **Service accounts** → **Create service account**.
   - Name: `newsai-inbox` → **Create and continue** → skip the roles → **Done**.
5. Click the new service account → the **Keys** tab → **Add key** → **Create new key** → **JSON** → **Create**.
   A `.json` file downloads. Keep it safe: it works like a password.
6. Note the service account's email. It looks like `newsai-inbox@your-project.iam.gserviceaccount.com`.

### Step B: share the folder with it

1. In **Google Drive**, make a folder, e.g. "NewsAI recordings".
2. Right-click it → **Share** → paste the service account email from A6 → role **Viewer** → **Send**.
3. Open the folder. The address bar shows something like
   `https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp`.
   The part after `folders/` is the **folder ID**.

### Step C: tell NewsAI (on Render)

1. Open **https://dashboard.render.com** → your NewsAI API service → **Environment**.
2. Add or edit:
   - `DRIVE_INBOX_FOLDER_ID` = the folder ID from B3
   - `DRIVE_SERVICE_ACCOUNT_JSON` = open the `.json` file from A5 in Notepad, copy **everything**, and paste it as the value
3. Press **Save changes**. Render restarts the service.

### Step D: check it

1. In NewsAI open **Workspace → Recordings inbox**. The chip **Google Drive folder** should say it is on.
2. Put a short audio file into the Drive folder and press **Check now**. It should appear within a minute.

From then on NewsAI checks the folder every hour while it is running, and every time someone opens the inbox. The free Render service sleeps when nobody uses it, so a file added at night shows up when someone next opens NewsAI.

To connect a recorder app: set it to save or sync its recordings into that same Drive folder. If the app can only save to its own folder, share **that** folder with the service account instead and use its ID.

---

## 4. Email

Use this when the recorder can email its recordings (or reporters forward them).

NewsAI reads one mailbox folder and picks up audio and video attachments up to 25 MB, from the last 7 days.

1. Use a mailbox NewsAI can log into. The newsletter mailbox works if it is already set up (`NEWSLETTER_IMAP_*` on Render). A separate address is tidier, e.g. recordings@yourdomain.
2. In that mailbox, make a folder (e.g. `Recordings`) and a rule that moves mail with audio attachments, or mail sent to that address, into it.
3. On Render → **Environment**, add:
   - `RECORDINGS_IMAP_FOLDER` = `Recordings`
   - Only for a **separate** mailbox, also:
     - `RECORDINGS_IMAP_HOST` (e.g. `imap.gmail.com`)
     - `RECORDINGS_IMAP_USER` (the email address)
     - `RECORDINGS_IMAP_PASSWORD` (for Gmail: an **app password**, made under Google Account → Security → 2-Step Verification → App passwords)
     - `RECORDINGS_IMAP_PORT` only if it isn't 993
4. **Save changes**, then in NewsAI open **Recordings inbox**. The chip **Email folder** should be on. Email yourself a short recording and press **Check now**.

---

## Good to know

- **Free limits:** the free transcription service handles about 2 hours of audio in any hour and about 8 hours a day. Past that a recording pauses with a message, and **Try again** later carries on from where it stopped.
- **Only the text is kept.** NewsAI deletes the audio after transcribing. Keep the original in Drive, the recorder app or the mailbox.
- **Something wrong?** The inbox shows a plain message on each recording. The chips at the top show which ways in are switched on.
