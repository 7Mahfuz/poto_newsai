import { useMutation, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Globe, Plus, Search } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { Button, Card, BlockHeading, Input } from './ui'
import { Tip } from './Tooltip'
import { openDeskTab } from '../lib/deskTabs'
import { api } from '../lib/api'
import { ago, easternDate, host } from '../lib/format'
import { platformOf, PLATFORM_LABEL } from '../lib/social'
import type { ArticleDetail, PostSearch, SearchOutcome, WebCheck, WebVerdict } from '../lib/types'

export const PROVIDER_NAME: Record<string, string> = {
  duckduckgo: 'DuckDuckGo', bing_news: 'Bing News', apify_google: 'Google (Apify)', searxng: 'SearXNG', brave: 'Brave', tavily: 'Tavily', exa: 'Exa', ddgs: 'ddgs',
}
const providerNames = (keys: string[]) => keys.map((p) => PROVIDER_NAME[p] ?? p).join(', ')

/** For comparing addresses: no scheme, no www., no query, no trailing slash (like the backend's norm_url). */
export function norm(url: string): string {
  try {
    const u = new URL(url)
    return `${u.hostname.toLowerCase().replace(/^www\./, '')}${u.pathname.replace(/\/$/, '')}`
  } catch {
    return url
  }
}

const OUTCOME: Record<SearchOutcome, { label: string; cls: string }> = {
  used: { label: 'Used in draft', cls: 'bg-success/15 text-success' },
  blocked: { label: 'Site blocks the app', cls: 'bg-accent/15 text-accent' },
  other_story: { label: 'Other story', cls: 'bg-panel-2 text-faint' },
  no_date: { label: 'No date', cls: 'bg-panel-2 text-faint' },
  already: { label: 'Already a source', cls: 'bg-panel-2 text-muted' },
  skipped: { label: 'Set aside', cls: 'bg-panel-2 text-faint' },
  not_opened: { label: 'Not opened', cls: 'bg-panel-2 text-faint' },
}

const WEB_VERDICT: Record<WebVerdict, { label: string; cls: string }> = {
  same: { label: 'Same story', cls: 'bg-success/15 text-success' },
  maybe: { label: 'Maybe', cls: 'bg-warning/15 text-warning' },
  different: { label: 'Other story', cls: 'bg-panel-2 text-faint' },
  unreadable: { label: "Couldn't read", cls: 'bg-panel-2 text-muted' },
}

/** The Add button for a page found on the web: reads it and lists it with the draft's sources (no rewrite). */
export function useAddSource(article: ArticleDetail, onUpdated: (d: ArticleDetail) => void) {
  const sourceKeys = new Set(article.sources.map((s) => norm(s.url)))
  const add = useMutation({
    mutationFn: (p: { url: string; title?: string }) => api.addSource(article.id, p.url, p.title),
    onSuccess: (d, p) => {
      onUpdated(d)
      toast.success('Added to the draft’s sources', {
        description: `${p.title || host(p.url)}. The text isn't changed yet: rewrite the draft to work it in.`,
        action: { label: 'Go to Rewrite', onClick: () => openDeskTab('rewrite') },
      })
    },
    onError: (e: Error) => toast.error("That page wasn't added", { description: e.message }),
  })
  const adding = add.isPending ? add.variables?.url : undefined
  const isSource = (url: string) => sourceKeys.has(norm(url))
  const addButton = (url: string, title: string, unreadable = false, label = 'Add') => {
    const already = isSource(url)
    const signedOff = article.status === 'approved' || article.status === 'published'
    return (
      <Button
        size="sm"
        variant="outline"
        className="h-7 shrink-0 px-2 text-xs"
        icon={<Plus className="size-3.5" />}
        loading={adding === url}
        disabled={already || unreadable || signedOff || add.isPending}
        disabledReason={
          already ? "Already one of the draft's sources."
            : unreadable ? "The site blocks the app, so it can't be read. Open it and copy what you need."
              : signedOff ? `This article is ${article.status}. Move it back to review to add sources.`
                : add.isPending ? 'Adding another page…' : undefined
        }
        tip={{ title: 'Add to the draft', description: "Reads the page and lists it with the draft's sources. Then use Rewrite with AI to work it into the story." }}
        onClick={() => add.mutate({ url, title })}
      >
        {label}
      </Button>
    )
  }
  return { addButton, isSource }
}

/** Research on the Review page: how the draft was made (what was searched, what came back, what was combined),
 *  and Search again with the editor's own words and choice of search, adding any page found to the draft. */
export function ResearchCard({ article, onUpdated, onOpenGoogle }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void; onOpenGoogle?: () => void }) {
  const sc = article.fact_check?.source_check
  const wc = article.fact_check?.web_check
  const { addButton } = useAddSource(article, onUpdated)
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between gap-2">
        <BlockHeading>Research</BlockHeading>
        {onOpenGoogle && (
          <Tip tip={{ title: 'Top news from Google', description: "Google's top results for this story in a side window, with Search again." }}>
            <button onClick={onOpenGoogle} className="inline-flex items-center gap-1 text-xs text-muted underline-offset-2 hover:text-ink hover:underline">
              <Search className="size-3.5" /> Google top news
            </button>
          </Tip>
        )}
      </div>
      {wc?.added && wc.added.length > 0 && (
        <p className="mt-3 rounded-lg bg-panel-2 px-3 py-2 text-xs text-muted">
          Also written from the same story on {[...new Set(wc.added.map((x) => x.outlet))].join(', ')} (found when the draft was made).
          {wc.photos_added ? ` ${wc.photos_added} photo${wc.photos_added === 1 ? '' : 's'} from other coverage ${wc.photos_added === 1 ? 'is' : 'are'} in the Images list.` : ''}
        </p>
      )}
      <Trail article={article} search={sc?.search} addButton={addButton} />
      <SearchAgain article={article} wc={wc} defaultQuery={wc?.query || sc?.search?.query || article.sources.find((s) => s.title)?.title || article.headline} onUpdated={onUpdated} />
      {wc && <WebCheckResult wc={wc} addButton={addButton} />}
    </Card>
  )
}

/** How the draft was made: the sources it was written from, and (for a social post) what the web search found. */
function Trail({ article, search, addButton }: { article: ArticleDetail; search?: PostSearch; addButton: (url: string, title: string, unreadable?: boolean) => ReactNode }) {
  const [showAside, setShowAside] = useState(false)
  const results = search?.results ?? []
  const shown = results.filter((r) => ['used', 'blocked', 'other_story', 'no_date'].includes(r.outcome))
  const aside = results.filter((r) => !shown.includes(r))
  const used = results.filter((r) => r.outcome === 'used').length
  const errors = Object.entries(search?.errors ?? {})
  return (
    <div className="mt-3 space-y-3 text-xs">
      <p className="text-sm text-ink">How this draft was made</p>
      <ol className="space-y-3 border-l border-line-soft pl-3">
        {search && (
          <li>
            <p className="text-muted">
              <span className="font-medium text-ink">Searched</span> “{search.query}” on {providerNames(search.providers) || 'no search'}
              {search.searched_at && ` · ${ago(search.searched_at)}`}
            </p>
            {search.note && <p className="mt-0.5 text-faint">{search.note}</p>}
            <p className="mt-0.5 text-faint">
              {results.length === 0
                ? 'No results came back.'
                : `${results.length} result${results.length === 1 ? '' : 's'}: ${used} used in the draft, ${shown.length - used} read or found and left out, ${aside.length} set aside.`}
            </p>
            {errors.map(([p, msg]) => (
              <p key={p} className="mt-0.5 text-faint"><span className="text-muted">{PROVIDER_NAME[p] ?? p}:</span> {msg}</p>
            ))}
            {shown.length > 0 && <ResultList rows={shown} addButton={addButton} />}
            {aside.length > 0 && (
              <div className="mt-2">
                <button type="button" className="text-muted hover:text-ink" onClick={() => setShowAside((v) => !v)} aria-expanded={showAside}>
                  {showAside ? 'Hide' : 'Show'} {aside.length} set aside (other stories by their headline, social pages, not opened)
                </button>
                {showAside && <ResultList rows={aside} addButton={addButton} />}
              </div>
            )}
          </li>
        )}
        <li>
          <p className="text-muted">
            <span className="font-medium text-ink">Combined</span> {article.sources.length} source{article.sources.length === 1 ? '' : 's'} into this draft:
          </p>
          <ul className="mt-1.5 space-y-1">
            {article.sources.map((s) => {
              const platform = platformOf(s.url)
              return (
                <li key={s.id} className="flex items-baseline gap-1.5">
                  <span className="shrink-0 rounded bg-panel-2 px-1.5 py-px text-[0.625rem] text-muted">
                    {platform ? `${PLATFORM_LABEL[platform]} post` : s.url.startsWith('internal://claude/') ? 'Claude notes' : s.url.startsWith('internal://') ? 'Our record' : 'Web page'}
                  </span>
                  {s.url.startsWith('http') ? (
                    <a href={s.url} target="_blank" rel="noreferrer" className="min-w-0 truncate font-medium text-accent hover:underline">{s.title || host(s.url)}</a>
                  ) : (
                    <span className="min-w-0 truncate text-ink">{s.title}</span>
                  )}
                </li>
              )
            })}
          </ul>
          <p className="mt-1.5 text-faint">
            The story itself never says where its facts came from (no “LinkedIn post” or “website”): sources are listed here for editors only.
          </p>
        </li>
      </ol>
    </div>
  )
}

function ResultList({ rows, addButton }: { rows: PostSearch['results']; addButton: (url: string, title: string, unreadable?: boolean) => ReactNode }) {
  return (
    <ul className="mt-2 space-y-1.5">
      {rows.map((r) => {
        const o = OUTCOME[r.outcome] ?? OUTCOME.skipped
        return (
          <li key={r.url} className="rounded-lg bg-panel-2 p-2">
            <div className="flex items-start gap-2">
              <span className={clsx('shrink-0 rounded px-1.5 py-0.5 text-[0.625rem] font-medium', o.cls)}>{o.label}</span>
              <a href={r.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 text-ink hover:underline">{r.title || host(r.url)}</a>
              {!['used', 'already'].includes(r.outcome) && addButton(r.url, r.title, r.outcome === 'blocked')}
            </div>
            <p className="mt-1 text-faint">
              {r.outcome !== 'used' && r.why ? `${r.why} · ` : ''}
              {r.outlet || host(r.url)}
              {r.published_at && ` · ${easternDate(r.published_at)}`}
              {r.providers.length > 0 && ` · ${providerNames(r.providers)}`}
            </p>
          </li>
        )
      })}
    </ul>
  )
}

/** Search again: the editor's own words, and which searches to ask (Google through Apify costs credit and a minute). */
function SearchAgain({ article, wc, defaultQuery, onUpdated }: { article: ArticleDetail; wc?: WebCheck; defaultQuery: string; onUpdated: (d: ArticleDetail) => void }) {
  const list = useQuery({ queryKey: ['web-search'], queryFn: api.webSearchProviders, staleTime: 5 * 60_000 })
  const on = (list.data?.providers ?? []).filter((p) => p.on)
  const [query, setQuery] = useState(defaultQuery)
  // Every search that is on, Google through Apify included (the default search; untick it for a quick, free search).
  const [picked, setPicked] = useState<string[] | null>(null)
  const chosen = picked ?? on.map((p) => p.key)
  const run = useMutation({
    mutationFn: () => api.webCheck(article.id, query, chosen),
    onSuccess: (d) => {
      onUpdated(d)
      const r = d.fact_check?.web_check
      if (!r) return
      const photos = r.photos_added ? ` ${r.photos_added} new photo${r.photos_added === 1 ? '' : 's'} from those pages ${r.photos_added === 1 ? 'is' : 'are'} in the Images list.` : ''
      if (r.same > 0) toast.success(`Found on ${r.same} other news ${r.same === 1 ? 'page' : 'pages'}`, { description: `${r.summary ?? ''}${photos}` })
      else toast.info('Not clearly found on other news pages', { description: `${r.summary ?? ''}${photos}` })
    },
    onError: (e: Error) => toast.error("The web search didn't run", { description: e.message }),
  })
  const toggle = (key: string) => setPicked(chosen.includes(key) ? chosen.filter((k) => k !== key) : [...chosen, key])
  const q = query.trim()
  const slow = chosen.includes('apify_google')
  return (
    <div className="mt-4 border-t border-line-soft pt-4">
      <p className="text-sm text-ink">{wc ? 'Search again' : 'Search the web'}</p>
      <p className="mt-0.5 text-xs text-faint">
        Change the words, pick the searches, and add any page that tells the story to the draft. No AI; nothing in the draft changes until you add a page.
      </p>
      <form
        className="mt-2 space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (q.length >= 3 && chosen.length) run.mutate()
        }}
      >
        <div className="flex gap-2">
          <Input value={query} onChange={(e) => setQuery(e.target.value)} maxLength={300} aria-label="Search words" className="h-9" placeholder="e.g. TEDCO Space Phoenix Systems investment" />
          <Button
            type="submit"
            size="sm"
            variant={wc ? 'outline' : 'primary'}
            className="h-9"
            loading={run.isPending}
            disabled={q.length < 3 || chosen.length === 0}
            disabledReason={q.length < 3 ? 'Type at least 3 characters.' : chosen.length === 0 ? 'Pick at least one search below.' : undefined}
            icon={<Search className="size-4" />}
            tip={{ title: 'Search', description: 'Searches the chosen services, opens the top pages and says which tell the same story as the draft.' }}
          >
            {run.isPending ? 'Searching…' : 'Search'}
          </Button>
        </div>
        {list.isError && <p className="text-xs text-danger">Couldn't load the list of searches: {(list.error as Error).message}</p>}
        {on.length > 0 && (
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Searches to ask">
            {on.map((p) => {
              const active = chosen.includes(p.key)
              return (
                <Tip key={p.key} tip={{ title: p.name, description: p.key === 'apify_google' ? 'Google results through Apify: takes about a minute and uses Apify credit (about $0.005 a search).' : p.needs }}>
                  <button
                    type="button"
                    aria-pressed={active}
                    onClick={() => toggle(p.key)}
                    className={clsx('rounded-pill border px-2.5 py-0.5 text-xs transition-colors', active ? 'border-accent bg-accent/10 text-ink' : 'border-line text-muted hover:border-faint')}
                  >
                    {p.name}
                  </button>
                </Tip>
              )
            })}
          </div>
        )}
      </form>
      {run.isPending && (
        <p className="mt-2 text-xs text-muted">
          <Globe className="mr-1 inline size-3.5" />
          Searching and opening the top pages{slow ? '. Google through Apify takes about a minute' : ''}.
        </p>
      )}
    </div>
  )
}

function WebCheckResult({ wc, addButton }: { wc: WebCheck; addButton: (url: string, title: string, unreadable?: boolean) => ReactNode }) {
  const [showOther, setShowOther] = useState(false)
  const lonely = wc.claims.filter((c) => !c.in_sources && !c.on_web)
  const confirmed = wc.claims.filter((c) => c.in_sources || c.on_web)
  const main = wc.pages.filter((p) => p.verdict !== 'different')
  const other = wc.pages.filter((p) => p.verdict === 'different')
  const errors = Object.entries(wc.errors ?? {})
  return (
    <div className="mt-3 space-y-3 text-xs">
      <div>
        {wc.summary && <p className="text-sm leading-snug text-ink">{wc.summary}</p>}
        {wc.note && <p className="text-sm text-muted">{wc.note}</p>}
        <p className="mt-1 text-faint">
          Searched “{wc.query}” on {providerNames(wc.providers) || 'nothing'} · {ago(wc.checked_at)}
          {wc.own_found && ' · the draft’s own source came up too'}
        </p>
      </div>
      {lonely.length > 0 && (
        <div className="rounded-lg border border-accent/30 bg-accent/10 p-2.5">
          <p className="text-ink">Check before publishing</p>
          <p className="mt-0.5 text-muted">In the draft, but not in its sources or in any page that tells the same story:</p>
          <div className="mt-1.5 flex flex-wrap gap-1">
            {lonely.map((c) => (
              <span key={c.kind + c.text} className="rounded-md bg-panel px-1.5 py-0.5 font-condensed text-ink">{c.text}</span>
            ))}
          </div>
        </div>
      )}
      {confirmed.length > 0 && (
        <p className="text-faint">
          Found:{' '}
          {confirmed.map((c, i) => (
            <span key={c.kind + c.text}>
              {i > 0 && ', '}
              <span className="text-muted">{c.text}</span>
              {c.on_web > 0 ? ` (${c.on_web} web ${c.on_web === 1 ? 'page' : 'pages'})` : ' (sources)'}
            </span>
          ))}
        </p>
      )}
      {main.length > 0 && <WebPages pages={main} addButton={addButton} />}
      {other.length > 0 && (
        <div>
          <button type="button" className="text-muted hover:text-ink" onClick={() => setShowOther((v) => !v)} aria-expanded={showOther}>
            {showOther ? 'Hide' : 'Show'} {other.length} {other.length === 1 ? 'page' : 'pages'} about other stories
          </button>
          {showOther && <div className="mt-2"><WebPages pages={other} addButton={addButton} /></div>}
        </div>
      )}
      {errors.length > 0 && (
        <ul className="space-y-1 text-faint">
          {errors.map(([p, msg]) => (
            <li key={p}><span className="text-muted">{PROVIDER_NAME[p] ?? p}:</span> {msg}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

function WebPages({ pages, addButton }: { pages: WebCheck['pages']; addButton: (url: string, title: string, unreadable?: boolean) => ReactNode }) {
  return (
    <ul className="space-y-2">
      {pages.map((p) => {
        const v = WEB_VERDICT[p.verdict]
        return (
          <li key={p.url} className="rounded-lg bg-panel-2 p-2.5">
            <div className="flex items-start gap-2">
              <span className={clsx('shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium', v.cls)}>{v.label}</span>
              <a href={p.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 text-ink hover:underline">
                {p.title || host(p.url)}
              </a>
              {addButton(p.url, p.title, p.verdict === 'unreadable')}
            </div>
            <p className="mt-1 text-faint">
              {p.outlet || host(p.url)}
              {p.published_at && ` · ${easternDate(p.published_at)}`}
            </p>
            <p className="mt-0.5 text-muted">
              {p.why}
              {p.verdict === 'unreadable' && p.hint && p.hint !== 'different' && ` Its search result looks like ${p.hint === 'same' ? 'the same story' : 'it may be the same story'}: open it to check.`}
            </p>
          </li>
        )
      })}
    </ul>
  )
}
