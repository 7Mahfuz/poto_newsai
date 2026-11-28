# NewsAI — Free US Public-Domain RSS Feeds (With Images)

> **Research & Verification Scope:** Live feed verification using NewsAI's `fetch_source()` (`backend/app/services/sources.py`, `rss.py`, `http.py`) plus copyright/licensing check.
> **Verified:** 2026-11-26

---

## 1. Key Takeaways & Legal Reality

1. **No mainstream general US news RSS feed is copyright-free across text and images.** Commercial/public outlets (NPR, PBS, CBS, ABC, NBC, NYT, AP, Reuters) protect their photography; RSS `<media:content>` / `<enclosure>` tags do not grant republication rights.
2. **US Federal Government works (`17 U.S.C. § 105`) are public domain in the United States**, making `.gov` / USAGM feeds the closest option for copyright-free news + photography.
3. **Critical catch — even `.gov` and USAGM feeds embed third-party copyrighted photos.** During live verification on `2026-11-26`, we observed:
   - `NOAA` (`https://www.noaa.gov/rss.xml`) served `GettyImages-1170308364.jpg` captioned `(Getty Images)` alongside `NOAA Satellites` imagery.
   - `VOA Top Stories` (`https://www.voanews.com/api/`) served `(AP Photo/Kathy Gannon, File)` and `(Courtesy photo)` alongside VOA staff photos.
   - `ShareAmerica` (`https://share.america.gov/feed/`) served `(Courtesy of Tom & Janet Adamson)` alongside `State Dept.` staff photos.
   - **Rule:** Never auto-publish source feed images without checking image captions/credits (or implementing Track B's wire-credit filter: `AP`, `Getty`, `Reuters`, `AFP`, `Shutterstock`, `Courtesy`). Also note `17 U.S.C. § 105` applies specifically under US copyright law.

---

## 2. Verified Active Public-Domain Feeds With Images

All feeds below returned HTTP 200, recent items (Nov 2026), and working `image_url` values via NewsAI's current `rss.py` parser (`_entry_image`), and have been added inline to `suggested_sources()` in `backend/app/api/sources.py`:

| Source | Category | Type | Verified Feed URL | Latest Item (Checked) | Images (`rss.py`) | Image Copyright Caveat |
| --- | --- | --- | --- | --- | --- | --- |
| **DVIDS News** | `US` | `rss` | `https://www.dvidshub.net/rss/news` | `2026-11-26` | `3/5` (`cloudfront.net`) | US military public affairs; verify individual asset credits for rare contractor/partner media |
| **DoD News** | `US` | `rss` | `https://www.defense.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=1&Site=945&max=10` | `2026-11-26` | `5/5` (`media.defense.gov`) | Official DoD news stories (links resolve to `war.gov`); `ContentType=800` on `war.gov` also provides feature stories |
| **NASA Image of the Day** | `Science` | `rss` | `https://www.nasa.gov/rss/dyn/lg_image_of_the_day.rss` | `2026-11-25` | `5/5` (`nasa.gov/wp-content/uploads/...`) | NASA imagery is public domain unless credited to an external partner/contractor (e.g., check `Credit: NASA/...`) |
| **NOAA News** *(updated from website)* | `Climate` | `rss` | `https://www.noaa.gov/rss.xml` | `2026-11-24` | `4/5` (`noaa.gov/...`) | **Mixed:** includes `NOAA` imagery **and** licensed `GettyImages-...` stock photos — verify credit before publishing |
| **ShareAmerica** | `US` | `rss` | `https://share.america.gov/feed/` | `2026-11-23` | `5/5` (`share.america.gov/wp-content/...`) | US Dept. of State public diplomacy; mixes `State Dept.` photos with `Courtesy ...` third-party photos |
| **VOA Top Stories** | `World` | `rss` | `https://www.voanews.com/api/` | `2026-11-25` | `5/5` (`gdb.voanews.com`) | **Mixed + volatile:** VOA staff content is US public domain, but articles frequently carry `AP`/`Reuters`/`AFP`/`Courtesy` photos; VOA/USAGM operations remain subject to ongoing court orders since March 2025 |

---

## 3. Verified Active Public-Domain Feeds Without Extracted Images (Reference)

These `.gov` feeds are active (`2026-11-25`/`26`), but `rss.py` currently returns `0` images for them:

| Source | Category | Type | Verified Feed URL | Latest Item | Notes |
| --- | --- | --- | --- | --- | --- |
| **NASA News Releases** *(already in `suggested`)* | `Science` | `rss` | `https://www.nasa.gov/news-release/feed/` | `2026-11-26` | Uses `content:encoded` (`entry.content`) + web `og:image` |
| **Library of Congress Blog** *(added to `suggested`)* | `General` | `rss` | `https://blogs.loc.gov/loc/feed/` | `2026-11-25` | Uses `content:encoded` (`entry.content`) + web `og:image` |
| **SEC Press Releases** *(already in `suggested`)* | `Business` | `rss` | `https://www.sec.gov/news/pressreleases.rss` | `2026-11-25` | Text-only press releases (`0/5` images) |
| **Federal Reserve Press** | `Business` | `rss` | `https://www.federalreserve.gov/feeds/press_all.xml` | `2026-11-25` | Text-only monetary/regulatory releases (`0/5` images) |
| **USGS All News** | `Science` | `rss` | `https://www.usgs.gov/news/all/feed` | `2026-11-25` | Text-only hazard/science releases (`0/5` images) |
| **The White House** *(already in `suggested`)* | `Politics` | `website` | `https://www.whitehouse.gov/news/` | heuristic | `/feed/` returns 404; web extraction gets text + generic `og:image` |

---

## 3B. Open-License Web & WordPress Sources Added to `suggested_sources()`

Added to capture both reporting and reference images via RSS `content:encoded`, WordPress `/wp-json/wp/v2/posts?_embed=1`, and `og:image` page extraction (while keeping `safe: False` until image rights/attribution are decided):

| Source | Category | Type | Feed URL | License / Image Rule |
| --- | --- | --- | --- | --- |
| **EFF Deeplinks** | `Technology` | `rss` | `https://www.eff.org/rss/updates.xml` | **CC BY 4.0** (attribution required; EFF-made graphics covered, skip third-party media) |
| **Mongabay** | `Climate` | `rss` | `https://news.mongabay.com/feed/` | Text **CC BY-ND**; **photos reusable only if credited to Mongabay or author** with original caption/credit |
| **Global Voices** | `World` | `rss` | `https://globalvoices.org/feed/` | Text **CC BY**; **images follow per-creator license** (no blanket permission) |
| **Creative Commons Blog** | `General` | `rss` | `https://creativecommons.org/feed/` | **CC BY 4.0** (attribution required; check third-party exceptions) |
| **Wikimedia Diff** | `Technology` | `rss` | `https://diff.wikimedia.org/feed/` | **CC BY-SA 4.0** (attribution + ShareAlike required; watch for third-party images) |

---

## 4. Excluded Feeds (Stale, Blocked, Closed, or Photo-Restricted)

Do **not** add these without a workaround or license fix:

- **VOA Section Sub-Feeds** (e.g., VOA USA `/api/zqboml-vomx-tpeivmy`, All About America `/api/zb__qtl-vomx-tpeqrtqq`, Immigration, Economy, Technology, Science & Health): **frozen at `2025-03-15`** (only main `/api/` continues updating).
- **DOJ (`https://www.justice.gov/rss.xml`):** stale archive frozen at **`2015-07-22`**; `https://www.justice.gov/feeds/opa/justice-news.xml` returns **404**.
- **CDC MMWR (`https://www.cdc.gov/mmwr/rss/mmwr.xml`):** stale archive frozen at **`2018-06-28`**.
- **USDA (`https://www.usda.gov/rss.xml`), NIH (`https://www.nih.gov/news-releases/feed.xml`), FEMA (`fema.gov`):** return **HTTP 403** (`Blocked`) to polite bot requests.
- **Wikinews (`en.wikinews.org`):** `CC BY 2.5` (attribution required), lacks reliable native RSS media enclosures, and **all language editions closed to read-only mode on `2026-05-04`**.
- **ProPublica / The Conversation / States Newsroom:** article text is `CC BY-ND` or `CC BY-NC-ND` (requires attribution and prohibits rewriting/derivation), while photographs are generally **excluded** or third-party licensed (Getty/AP/Shutterstock).

---

## 5. Image Extraction & Parser Status

1. **Upgraded `rss.py` (`_entry_image`):** Now inspects `entry.content` (`content:encoded`), single-quoted `src='...'`, unescapes HTML entities (`&amp;`, `&#038;`), resolves relative image URLs via `urljoin`, and filters out 1x1 tracking pixels / `pixel.wp.com` beacons.
2. **Added `wordpress.py` (`wp-json/wp/v2/posts?_embed=1`):** Supports `type="wordpress"` sources directly, acts as a fallback on `type="website"`, and enriches WordPress RSS feeds with `wp:featuredmedia` when feed items omit images.
3. **Upgraded `website.py` (`from_news_sitemap`):** Extracts `<image:image><image:loc>` from news sitemaps.
4. **Images still stay `safe: False` today:** Regardless of feed source, `backend/app/services/images.py` marks all `reference_images` as `"safe": False` (`"Copyrighted"`) so captured images appear in the Review panel as references until credit filtering / `Source.images_public_domain` policy is added.
