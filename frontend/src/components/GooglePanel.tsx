import { useMutation, useMutationState, useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'motion/react'
import { ExternalLink, Search, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { toast } from 'sonner'
import { Button } from './ui'
import { Tip } from './Tooltip'
import { useAddSource } from './ResearchCard'
import { api } from '../lib/api'
import { ago, easternDate, host } from '../lib/format'
import type { ArticleDetail, GoogleSearch } from '../lib/types'

const TOP = 5

/** Google's own results page for these words, past month (like the app's search), in a new tab. */
export const googleUrl = (q: string) => `https://www.google.com/search?${new URLSearchParams({ q, tbs: 'qdr:m' })}`

type Row = GoogleSearch['results'][number]

/** The words the panel starts with: the last Google search, else what the draft was found with, else its source's headline. */
export function googleDefaultQuery(article: ArticleDetail): string {
  const fc = article.fact_check
  return fc?.google?.query || fc?.source_check?.search?.query || article.sources.find((s) => s.title)?.title || article.headline
}

/** The side window on the Review page: Google's top news for this story (searched through Apify, since Google's
 *  own page can't be shown inside the app), Search again with other words, and Add any result to the draft. */
export function GooglePanel({ article, open, onClose, onUpdated }: {
  article: ArticleDetail
  open: boolean
  onClose: () => void
  onUpdated: (d: ArticleDetail) => void
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-40 lg:pointer-events-none">
          {/* Small screens: the panel covers the page, so a tap outside closes it. Wide screens: the draft stays usable. */}
          <div className="absolute inset-0 bg-canvas/70 backdrop-blur-sm lg:hidden" onClick={onClose} />
          <motion.aside
            role="dialog"
            aria-label="Top news from Google"
            initial={{ x: '100%' }}
            animate={{ x: 0 }}
            exit={{ x: '100%' }}
            transition={{ type: 'spring', stiffness: 380, damping: 38 }}
            className="pointer-events-auto absolute inset-y-0 right-0 flex w-full max-w-[30rem] flex-col border-l border-line bg-canvas shadow-[-24px_0_48px_-24px_rgba(0,0,0,0.35)]"
          >
            <PanelBody article={article} onClose={onClose} onUpdated={onUpdated} />
          </motion.aside>
        </div>
      )}
    </AnimatePresence>
  )
}

function PanelBody({ article, onClose, onUpdated }: { article: ArticleDetail; onClose: () => void; onUpdated: (d: ArticleDetail) => void }) {
  const list = useQuery({ queryKey: ['web-search'], queryFn: api.webSearchProviders, staleTime: 5 * 60_000 })
  const googleOn = list.data?.providers.some((p) => p.key === 'apify_google' && p.on)
  const saved = article.fact_check?.google
  // Before the first Google search here: the Google results the draft's own search kept (titles only).
  const fromDraft = article.fact_check?.source_check?.search
  const earlier: Row[] = saved ? [] : (fromDraft?.results ?? [])
    .filter((r) => r.providers.includes('apify_google'))
    .map((r) => ({ url: r.url, title: r.title, snippet: '', outlet: r.outlet || host(r.url), published_at: r.published_at }))
  const rows = saved?.results ?? earlier
  const [query, setQuery] = useState(() => googleDefaultQuery(article))
  const [showAll, setShowAll] = useState(false)
  const { addButton, isSource } = useAddSource(article, onUpdated)

  const key = ['google', article.id]
  const run = useMutation({
    mutationKey: key,
    mutationFn: () => api.google(article.id, query),
    onSuccess: (d) => {
      onUpdated(d)
      setShowAll(false)
      const n = d.fact_check?.google?.results.length ?? 0
      if (n) toast.success(`Google found ${n} result${n === 1 ? '' : 's'}`, { description: `Top ${Math.min(TOP, n)} shown first. Add any page that tells this story to the draft.` })
      else toast.info('Google found nothing from the past month', { description: 'Try fewer or different words.' })
    },
    onError: (e: Error) => toast.error("Google search didn't run", { description: e.message }),
  })
  // A search started before the panel was closed and opened again is still running: show it, don't start another.
  const startedAt = useMutationState({ filters: { mutationKey: key, status: 'pending' }, select: (m) => m.state.submittedAt })[0]
  const busy = startedAt !== undefined
  const elapsed = useElapsed(startedAt)
  const q = query.trim()
  const shown = showAll ? rows : rows.slice(0, TOP)

  return (
    <>
      <div className="flex items-center justify-between gap-3 border-b border-line-soft px-5 py-4">
        <div>
          <p className="text-base font-medium text-ink">Top news from Google</p>
          <p className="text-xs text-faint">Past month, United States. For your research only: nothing is added unless you add it.</p>
        </div>
        <Tip tip={{ title: 'Close', description: 'Close the Google panel (Esc).' }}>
          <button aria-label="Close Google panel" onClick={onClose} className="rounded-md p-1.5 text-muted hover:bg-panel-2 hover:text-ink"><X className="size-5" /></button>
        </Tip>
      </div>

      <form
        className="border-b border-line-soft px-5 py-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (googleOn && q.split(/\s+/).length >= 2 && !busy) run.mutate()
        }}
      >
        <label className="flex h-11 items-center gap-2 rounded-full border border-line bg-panel px-4 shadow-sm focus-within:border-faint focus-within:shadow-md">
          <Search className="size-4 shrink-0 text-faint" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            maxLength={300}
            aria-label="Google search words"
            placeholder="e.g. TEDCO Space Phoenix Systems investment"
            className="min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-faint"
          />
          {query && (
            <button type="button" aria-label="Clear the words" onClick={() => setQuery('')} className="text-faint hover:text-ink"><X className="size-4" /></button>
          )}
        </label>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button
            type="submit"
            size="sm"
            variant="primary"
            loading={busy}
            disabled={!googleOn || q.split(/\s+/).length < 2}
            disabledReason={
              list.isLoading ? 'Checking which searches are switched on…'
                : !googleOn ? 'Google search is switched off on the server. Ask an admin to set APIFY_GOOGLE_ENABLED=true (it needs an Apify token). You can still open Google in a new tab.'
                  : q.split(/\s+/).length < 2 ? 'Type at least two words.' : undefined
            }
            icon={<Search className="size-4" />}
            tip={{ title: 'Search again in Google', description: 'Asks Google for these words (past month) and lists the top results here. Takes about a minute and uses a little Apify credit (about $0.005).' }}
          >
            {busy ? `Searching Google… ${elapsed}s` : saved ? 'Search again in Google' : 'Search Google'}
          </Button>
          <Tip tip={{ title: 'Open in Google', description: "Opens Google's own results page for these words in a new tab. Free and instant." }}>
            <a
              href={googleUrl(q || googleDefaultQuery(article))}
              target="_blank"
              rel="noreferrer"
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-panel px-3 text-[0.8125rem] text-ink hover:border-faint hover:bg-panel-2"
            >
              Open in Google <ExternalLink className="size-3.5" />
            </a>
          </Tip>
        </div>
        <p className="mt-2 text-xs text-faint">
          {busy
            ? 'Google through Apify usually takes about a minute. You can keep reading the draft meanwhile.'
            : 'Each search takes about a minute and uses a little Apify credit.'}
        </p>
      </form>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain px-5 py-4">
        {rows.length > 0 && (
          <p className="mb-3 text-xs text-faint">
            {saved
              ? <>Results for <span className="text-muted">“{saved.query}”</span> · searched {ago(saved.searched_at)}</>
              : <>Google results from when the draft was written{fromDraft?.query ? <> (<span className="text-muted">“{fromDraft.query}”</span>)</> : null}</>}
          </p>
        )}
        {rows.length === 0 && !busy && (
          <div className="rounded-xl border border-dashed border-line px-4 py-8 text-center">
            <p className="text-sm text-ink">{saved ? 'Google found nothing from the past month.' : 'No Google search for this story yet.'}</p>
            <p className="mt-1 text-xs text-faint">
              {saved ? 'Try fewer or different words, or open Google in a new tab.'
                : googleOn ? 'Check the words above and press Search Google.' : 'Google search is switched off on the server. Open Google in a new tab instead.'}
            </p>
          </div>
        )}
        {busy && rows.length === 0 && <ResultSkeleton />}
        <ol className={busy ? 'space-y-5 opacity-50' : 'space-y-5'}>
          {shown.map((r, i) => (
            <li key={r.url}>
              <Result row={r} rank={i + 1} isSource={isSource(r.url)} add={addButton(r.url, r.title)} />
            </li>
          ))}
        </ol>
        {rows.length > TOP && (
          <button onClick={() => setShowAll(!showAll)} className="mt-5 text-sm text-muted underline-offset-2 hover:text-ink hover:underline">
            {showAll ? `Show the top ${TOP} only` : `Show ${rows.length - TOP} more`}
          </button>
        )}
      </div>
    </>
  )
}

/** One result, laid out like Google's: site, address, blue headline, date and snippet. */
function Result({ row, rank, isSource, add }: { row: Row; rank: number; isSource: boolean; add: ReactNode }) {
  const site = row.outlet || host(row.url)
  return (
    <div className="flex gap-3">
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-full border border-line-soft bg-panel-2 text-xs font-medium uppercase text-muted">
            {site.replace(/^www\./, '').charAt(0)}
          </span>
          <div className="min-w-0 leading-tight">
            <p className="truncate text-sm text-ink">{site}</p>
            <p className="truncate text-xs text-faint">{crumbs(row.url)}</p>
          </div>
        </div>
        <a
          href={row.url}
          target="_blank"
          rel="noreferrer"
          className="mt-1.5 block text-[1.0625rem] leading-snug text-[#1a0dab] hover:underline visited:text-[#681da8] dark:text-[#8ab4f8] dark:visited:text-[#c58af9]"
        >
          <span className="sr-only">Result {rank}: </span>{row.title || row.url}
        </a>
        {(row.published_at || row.snippet) && (
          <p className="mt-1 line-clamp-3 text-sm text-muted">
            {row.published_at && <span className="text-faint">{easternDate(row.published_at)} — </span>}
            {row.snippet}
          </p>
        )}
        {isSource && <span className="mt-1.5 inline-block rounded-full bg-success/15 px-2 py-0.5 text-[0.6875rem] text-success">Already a source</span>}
      </div>
      {!isSource && <div className="pt-1">{add}</div>}
    </div>
  )
}

/** "nytimes.com › 2026 › 12 › story" */
function crumbs(url: string): string {
  try {
    const u = new URL(url)
    const parts = u.pathname.split('/').filter(Boolean).map((p) => decodeURIComponent(p)).slice(0, 3)
    return [u.hostname.replace(/^www\./, ''), ...parts].join(' › ')
  } catch {
    return url
  }
}

function ResultSkeleton() {
  return (
    <div className="space-y-5" aria-hidden>
      {Array.from({ length: TOP }, (_, i) => (
        <div key={i} className="animate-pulse space-y-2">
          <div className="flex items-center gap-2"><div className="size-7 rounded-full bg-panel-2" /><div className="h-3 w-32 rounded bg-panel-2" /></div>
          <div className="h-4 w-4/5 rounded bg-panel-2" />
          <div className="h-3 w-full rounded bg-panel-2" />
        </div>
      ))}
    </div>
  )
}

/** Seconds since `since` (a timestamp), ticking each second; 0 when there is none. */
function useElapsed(since: number | undefined): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (since === undefined) return
    setNow(Date.now())
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [since])
  return since ? Math.max(0, Math.round((now - since) / 1000)) : 0
}
