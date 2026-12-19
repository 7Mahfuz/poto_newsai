# Web search: SearXNG and the other search providers

NewsAI can look a story up on the web **without AI**. The Review page's **On the web** card searches the source's
headline, opens the top pages, and says which pages tell the same story. It also lists the draft's numbers and names
that are in no source and on no page. Social posts with no readable link use the same search to find their story.

You can see which searches are on, and try one, in **Settings → Web search**.

## The providers

| Provider | Cost | What to set in `.env` | Notes |
|---|---|---|---|
| DuckDuckGo | free, no key | `DUCKDUCKGO_ENABLED=true` (default) | Reads `html.duckduckgo.com`, whose robots.txt allows programs. Gives no dates. |
| Bing News RSS | free, no key | `BING_NEWS_ENABLED=true` (default) | News results with dates. |
| SearXNG | free, your own server | `SEARXNG_URL`, optional `SEARXNG_TOKEN` | Asks many engines at once. Setup below. |
| Brave Search | free monthly credit, then paid | `BRAVE_API_KEY` | Key: https://api-dashboard.search.brave.com |
| Tavily | 1,000 free searches a month | `TAVILY_API_KEY` | Key: https://app.tavily.com |
| Exa | free starting credit | `EXA_API_KEY` | Key: https://dashboard.exa.ai |
| ddgs (DuckDuckGo news) | free, no key | `DDGS_ENABLED=true` (off by default) | Good dated news results. It presents itself as a web browser and reads a DuckDuckGo address whose robots.txt asks programs to stay away, so it's off unless you choose it. |

Other settings:

- `WEB_SEARCH_PROVIDERS`: the order to ask them in, for example `duckduckgo,bing_news,searxng,brave,tavily,exa,ddgs`. All the providers that are on are asked at the same time. This order decides which results come first.
- `WEB_SEARCH_MAX_RESULTS=8`: how many results to take from each provider.
- `WEB_CHECK_PAGES=6`: how many pages the On the web check opens and reads.

After changing `.env`, restart the API. On Render, set the same names under the service's **Environment** tab. Render restarts the service by itself.

## SearXNG: run your own

SearXNG is a free, open-source search engine. It asks Google, Bing, DuckDuckGo, Brave and others for you, and it
can answer in JSON, which is what NewsAI needs. Public SearXNG servers turn JSON off and block programs, so use your
own.

### Option A: on your computer (Docker), for local testing

1. Install Docker Desktop.
2. In a new folder, for example `C:\searxng`, run in PowerShell:

   ```powershell
   docker run -d --name searxng -p 8888:8080 -v "${PWD}\searxng:/etc/searxng" -e "SEARXNG_BASE_URL=http://localhost:8888/" searxng/searxng
   ```

3. Stop it once (`docker stop searxng`) and open `C:\searxng\searxng\settings.yml`, which the first start created.
   Make two changes:

   ```yaml
   server:
     secret_key: "put-a-long-random-text-here"   # anything long and random
     limiter: false                               # your own server: no bot limiter needed
   search:
     formats:
       - html
       - json                                     # NewsAI reads JSON: without this SearXNG answers 403
   ```

4. Start it again: `docker start searxng`. Open http://localhost:8888/search?q=test&format=json in a browser. You
   should see JSON, not an error.
5. In `.env`: `SEARXNG_URL=http://localhost:8888`. Restart the API, then check **Settings → Web search**:
   SearXNG should be **on**. Try a search there.

### Option B: on Render, for the live site

1. In Render, choose **New → Web Service → Deploy an existing image**, and use the image `searxng/searxng`.
2. Instance type: Free works, though it sleeps after 15 minutes and the first search then waits about 30 seconds.
   Starter ($7 a month) stays awake.
3. Environment variables:
   - `SEARXNG_BASE_URL` = the service's own address, for example `https://potomac-searxng.onrender.com/`
   - `SEARXNG_SECRET` = a long random text
4. JSON must be switched on. The image's default `settings.yml` has only HTML. The simplest way is a small repository
   with a `Dockerfile`:

   ```dockerfile
   FROM searxng/searxng
   COPY settings.yml /etc/searxng/settings.yml
   ```

   Use the `settings.yml` from step 3 of Option A, and deploy that repository instead of the bare image.
5. Keep the server to yourself. Anyone who knows the address can use it, so either:
   - keep the address private; or
   - put it behind a proxy that checks a header, and set `SEARXNG_TOKEN` in NewsAI. NewsAI sends it as
     `Authorization: Bearer <token>`. SearXNG itself doesn't check tokens.
6. In the NewsAI API service on Render, set `SEARXNG_URL` to the SearXNG address. Render restarts the API.

### If it doesn't work

- **"SearXNG refused JSON"** (HTTP 403): `json` is missing under `search: formats` in `settings.yml`.
- **HTTP 429 or empty results**: `server: limiter` is on. Turn it off on your own server.
- **Some engines give nothing**: Google and others sometimes block SearXNG servers on cloud hosts. Turn engines on or
  off under `engines:` in `settings.yml`. The news category uses Bing News, DuckDuckGo News, Yahoo News and others.
- **Slow first search on Render Free**: the server was asleep. Later searches are fast.

## What the check can't do

- Many news sites (technical.ly, bizjournals, Axios) don't let programs read their pages. Those pages are listed as
  **Couldn't read**, with a guess from the search result's own title, so you can open them yourself.
- The check compares words, numbers and dates. It can mistake two announcements by the same company for one story.
  Open the page before relying on it.
