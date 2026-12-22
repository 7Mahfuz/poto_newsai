import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  CalendarDays,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  ExternalLink,
  FileCheck2,
  Newspaper,
  Radar,
  Search,
  Sparkles,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { ApiError, api } from '../lib/api'
import { ago, friendlyAiError, host, plural } from '../lib/format'
import { inkForName } from '../lib/ink'
import { outletFor } from '../lib/sources'
import type { ScanItem, ScanResult, Tone } from '../lib/types'
import { Tip } from './Tooltip'
import { Button, Card, Field, Input, SafeImg, Select, Skeleton, Textarea } from './ui'

const MAX_PICK = 8 // backend ComposePickedIn max_length

/** One way to scan: e.g. "Your sources" or "Free public feeds". */
export type ScanMode = {
  key: string
  label: string
  run: () => Promise<ScanResult>
  /** The last saved scan (null if never scanned): shown at once, without reading the feeds. */
  saved?: () => Promise<ScanResult | null>
  feedCount: number
  intro: ReactNode
  /** Shown when there is nothing to scan (feedCount 0). */
  emptyHint?: ReactNode
}


// ---- Dates ---------------------------------------------------------------

/** Date-only values arrive as midnight UTC; show them as that calendar day, not the evening before in US time. */
function toLocal(iso: string): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})T00:00:00(?:\.0+)?(?:Z|\+00:00)$/.exec(iso)
  return m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(iso)
}
const isDateOnly = (iso: string) => /T00:00:00(?:\.0+)?(?:Z|\+00:00)$/.test(iso)
const itemDate = (i: ScanItem) => i.published_at ?? i.event_start

const monthName = new Intl.DateTimeFormat('en-US', { month: 'long' })
const dayLabel = new Intl.DateTimeFormat('en-US', { weekday: 'short', month: 'short', day: 'numeric' })
const timeLabel = new Intl.DateTimeFormat('en-US', { hour: 'numeric', minute: '2-digit' })

function dayHeading(d: Date): string {
  const today = new Date()
  const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1)
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1)
  const same = (a: Date, b: Date) => a.toDateString() === b.toDateString()
  const prefix = same(d, today) ? 'Today · ' : same(d, yesterday) ? 'Yesterday · ' : same(d, tomorrow) ? 'Tomorrow · ' : ''
  return prefix + dayLabel.format(d)
}

type Day = { key: string; date: Date; items: ScanItem[] }
type Month = { key: string; label: string; count: number; days: Day[] }
type Year = { key: string; year: number; count: number; months: Month[] }

/** Keeps the server's order (newest first for news, soonest first for events). */
function groupByDate(items: ScanItem[]): { years: Year[]; undated: ScanItem[] } {
  const years: Year[] = []
  const undated: ScanItem[] = []
  for (const item of items) {
    const iso = itemDate(item)
    if (!iso) {
      undated.push(item)
      continue
    }
    const d = toLocal(iso)
    const yKey = `${d.getFullYear()}`
    const mKey = `${yKey}-${d.getMonth()}`
    const dKey = `${mKey}-${d.getDate()}`
    let y = years.find((x) => x.key === yKey)
    if (!y) years.push((y = { key: yKey, year: d.getFullYear(), count: 0, months: [] }))
    let m = y.months.find((x) => x.key === mKey)
    if (!m) y.months.push((m = { key: mKey, label: monthName.format(d), count: 0, days: [] }))
    let day = m.days.find((x) => x.key === dKey)
    if (!day) m.days.push((day = { key: dKey, date: new Date(d.getFullYear(), d.getMonth(), d.getDate()), items: [] }))
    day.items.push(item)
    y.count++
    m.count++
  }
  return { years, undated }
}

// ---- Panel ---------------------------------------------------------------

export function NewsScan({
  title,
  modes,
  extraSteps,
  className,
  autoScan = false,
}: {
  title: string
  modes: ScanMode[]
  /** Fetch on first open when nothing was saved yet ("Fetch news" fetches again). */
  autoScan?: boolean
  /** Optional, page-specific box shown under the "how to write a story" steps. */
  extraSteps?: (data: ScanResult) => ReactNode
  className?: string
}) {
  const [modeKey, setModeKey] = useState(modes[0].key)
  const mode = modes.find((m) => m.key === modeKey) ?? modes[0]
  const qc = useQueryClient()
  // The saved list loads at once (no feeds read). Only a list that was never scanned is fetched by itself.
  const saved = useQuery({
    queryKey: ['scan', mode.key],
    queryFn: async () => (mode.saved ? await mode.saved() : null) ?? (autoScan ? await mode.run() : null),
    enabled: mode.feedCount > 0 && (!!mode.saved || autoScan),
    staleTime: 30_000,
    gcTime: 60 * 60_000,
    retry: false,
    refetchOnWindowFocus: false,
  })
  // Reading the feeds again (30-60 s) happens only when the editor asks for it.
  const fetchNews = useMutation({
    mutationFn: mode.run,
    onSuccess: (data) => qc.setQueryData(['scan', mode.key], data),
  })
  const scan = {
    data: saved.data ?? undefined,
    isFetching: fetchNews.isPending || (saved.isFetching && !saved.data),
    isError: fetchNews.isError || saved.isError,
    error: fetchNews.error ?? saved.error,
    refetch: () => fetchNews.mutate(),
  }

  return (
    <Card className={clsx('overflow-hidden', className)}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line-soft px-4 py-4 sm:px-5">
        <div className="max-w-2xl">
          <h2 className="flex items-center gap-2 text-base font-semibold"><Radar className="size-4 text-accent" /> {title}</h2>
          {modes.length > 1 && (
            <div className="mt-2 inline-flex rounded-lg border border-line-soft p-0.5" role="tablist" aria-label="What to scan">
              {modes.map((m) => (
                <Tip
                  key={m.key}
                  disabled={scan.isFetching}
                  tip={{
                    title: m.label,
                    description: `Scan headlines from this group (${m.feedCount} feed${m.feedCount === 1 ? '' : 's'}).`,
                    disabledReason: 'Wait for the current scan to finish.',
                  }}
                >
                  <button
                    role="tab"
                    aria-selected={m.key === mode.key}
                    disabled={scan.isFetching}
                    onClick={() => setModeKey(m.key)}
                    className={clsx('rounded-md px-3 py-1 text-sm transition-colors disabled:opacity-50', m.key === mode.key ? 'bg-accent/15 text-ink' : 'text-muted hover:text-ink')}
                  >
                    {m.label} <span className="font-mono text-[0.6875rem] text-faint">{m.feedCount}</span>
                  </button>
                </Tip>
              ))}
            </div>
          )}
          <p className="mt-2 text-sm text-muted">{mode.intro}</p>
        </div>
        <Button
          variant={scan.data ? 'outline' : 'primary'}
          icon={<Radar className="size-4" />}
          loading={scan.isFetching}
          disabled={!mode.feedCount}
          tip={{
            title: scan.data ? 'Fetch news again' : 'Fetch news',
            description: `Read ${plural(mode.feedCount, 'feed')} now for new headlines and events (30-60 seconds). The list is saved, so opening this page again shows it without fetching.`,
            effect: 'hero',
          }}
          disabledReason={!mode.feedCount ? 'There is nothing to scan yet.' : undefined}
          onClick={() => scan.refetch()}
        >
          {scan.isFetching ? <>Fetching… <Elapsed />s</> : scan.data ? 'Fetch news again' : 'Fetch news'}
        </Button>
      </div>

      <Guide />

      {!mode.feedCount ? (
        <p className="px-6 py-10 text-center text-sm text-faint">{mode.emptyHint ?? 'There are no feeds to scan here yet.'}</p>
      ) : scan.isFetching ? (
        <div className="space-y-3 px-4 py-5 sm:px-5">
          <p className="text-sm text-muted">
            Getting the latest news from {plural(mode.feedCount, 'feed')}. This takes 30–60 seconds (we pause between requests to the
            same site so we aren't blocked), plus up to a minute if the server was asleep.
          </p>
          {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-14" />)}
        </div>
      ) : scan.isError ? (
        <div className="m-4 rounded-xl border border-danger/30 bg-danger/5 p-4 text-sm sm:m-5">
          <p className="flex items-center gap-2 font-medium text-danger"><CircleAlert className="size-4" /> Couldn't get the news</p>
          <p className="mt-1 text-muted">{(scan.error as Error).message}. Check that the API is awake, then press Fetch news.</p>
        </div>
      ) : scan.data ? (
        <ScanResults key={`${mode.key}-${scan.data.scanned_at}`} data={scan.data} extraSteps={extraSteps} />
      ) : (
        <div className="grid place-items-center px-6 py-10 text-center text-sm text-faint">
          <div>
            <Newspaper className="mx-auto mb-2 size-6" />
            Press <span className="text-ink">Fetch news</span>. You'll see the headlines sorted by year, month and day,
            <br className="hidden sm:block" /> and can pick the ones you want the AI to write a story from.
          </div>
        </div>
      )}
    </Card>
  )
}

/** Seconds since it mounted; render it only while something is running. */
function Elapsed() {
  const [s, setS] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setS((n) => n + 1), 1000)
    return () => clearInterval(t)
  }, [])
  return <>{s}</>
}

function ScanResults({ data, extraSteps }: { data: ScanResult; extraSteps?: (data: ScanResult) => ReactNode }) {
  const [kind, setKind] = useState<Kind>('all')
  const [org, setOrg] = useState('all')
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<Map<string, ScanItem>>(new Map())
  const [writing, setWriting] = useState(false)

  const togglePick = (i: ScanItem) =>
    setPicked((prev) => {
      const next = new Map(prev)
      if (next.has(i.url)) next.delete(i.url)
      else if (next.size < MAX_PICK) next.set(i.url, i)
      return next
    })

  const answered = data.feeds.filter((f) => f.ok)
  const failed = data.feeds.filter((f) => !f.ok)
  const kinds = KINDS.map((k) => ({ ...k, items: k.pick(data) })).filter((k) => k.key === 'all' || k.items.length)
  const current = kinds.find((k) => k.key === kind) ?? kinds[0]
  const pool = current.items
  const needle = q.trim().toLowerCase()
  const matches = (i: ScanItem) => !needle || `${i.title} ${i.summary ?? ''} ${i.org_name} ${host(i.url)}`.toLowerCase().includes(needle)
  const shown = pool.filter((i) => (org === 'all' || i.org_id === org) && matches(i))
  // Organization chips, busiest first, counted within the chosen kind and search.
  const orgCounts = new Map<string, { name: string; n: number }>()
  for (const i of pool) if (matches(i)) orgCounts.set(i.org_id, { name: i.org_name, n: (orgCounts.get(i.org_id)?.n ?? 0) + 1 })
  const orgChips = [...orgCounts.entries()].sort((a, b) => b[1].n - a[1].n || a[1].name.localeCompare(b[1].name))
  const allCount = [...orgCounts.values()].reduce((n, o) => n + o.n, 0)
  const writeOne = (i: ScanItem) => {
    setPicked(new Map([[i.url, i]]))
    setWriting(true)
  }

  return (
    <div className={clsx(picked.size > 0 && 'pb-24')}>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-b border-line-soft bg-panel-2/30 px-4 py-3 text-sm sm:px-5">
        <span><span className="font-semibold">{data.items.length}</span> <span className="text-muted">news items</span></span>
        {data.events.length > 0 && <span><span className="font-semibold">{data.events.length}</span> <span className="text-muted">upcoming events</span></span>}
        <span>
          <span className={clsx('font-semibold', failed.length ? 'text-accent' : 'text-success')}>{answered.length} of {data.feeds.length}</span>{' '}
          <span className="text-muted">feeds answered</span>
        </span>
        <Tip tip={{ title: 'Saved list', description: `Fetched ${new Date(data.scanned_at).toLocaleString()}. Press Fetch news again for newer headlines.` }}>
          <span className="ml-auto font-mono text-[0.6875rem] text-faint">saved list · fetched {ago(data.scanned_at)}</span>
        </Tip>
      </div>

      {failed.length > 0 && (
        <details className="border-b border-line-soft px-4 py-2.5 text-sm sm:px-5">
          <summary className="cursor-pointer text-accent">{plural(failed.length, 'feed')} returned nothing. See why</summary>
          <ul className="mt-2 space-y-1 text-muted">
            {failed.map((f) => <li key={f.feed_id}><span className="text-ink">{f.org_name} · {f.label}:</span> {f.error}</li>)}
          </ul>
        </details>
      )}

      {extraSteps?.(data)}

      <div className="space-y-3 border-b border-line-soft px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center gap-2">
          {kinds.length > 1 && (
            <div className="flex flex-wrap rounded-lg border border-line-soft p-0.5" role="tablist" aria-label="What kind of news">
              {kinds.map((k) => (
                <Tip key={k.key} tip={{ title: k.label, description: k.hint }}>
                  <button
                    role="tab"
                    aria-selected={current.key === k.key}
                    onClick={() => setKind(k.key)}
                    className={clsx('rounded-md px-3 py-1.5 text-sm transition-colors', current.key === k.key ? 'bg-accent/15 text-ink' : 'text-muted hover:text-ink')}
                  >
                    {k.label} <span className="font-mono text-[0.6875rem] text-faint">{k.items.length}</span>
                  </button>
                </Tip>
              ))}
            </div>
          )}
          <div className="relative min-w-0 flex-1 basis-48">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
            <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search headlines, e.g. a company or topic" className="!h-9 !pl-9 text-sm" aria-label="Search headlines" />
          </div>
        </div>
        {kinds.length > 1 && <p className="text-xs text-faint">{current.hint}</p>}
        {orgChips.length > 1 && (
          <div className="flex flex-wrap gap-1.5" aria-label="Filter by organization">
            <OrgChip active={org === 'all'} onClick={() => setOrg('all')} label="All" count={allCount} />
            {orgChips.map(([id, o]) => (
              <OrgChip key={id} active={org === id} onClick={() => setOrg(org === id ? 'all' : id)} label={o.name} count={o.n} />
            ))}
          </div>
        )}
      </div>

      {shown.length ? (
        <Timeline
          key={`${current.key}-${org}-${needle}`}
          items={shown}
          expandAll={!!needle || org !== 'all'}
          picked={picked}
          onPick={togglePick}
          onWriteOne={writeOne}
        />
      ) : (
        <p className="px-4 py-10 text-center text-sm text-faint sm:px-5">
          {pool.length ? 'Nothing matches this filter.' : 'Nothing was found.'}
        </p>
      )}

      {picked.size > 0 && <PickBar picked={picked} onClear={() => setPicked(new Map())} onWrite={() => setWriting(true)} />}
      {writing && (
        <WriteDialog
          picked={picked}
          onRemove={togglePick}
          onClose={() => setWriting(false)}
          onDone={() => {
            setWriting(false)
            setPicked(new Map())
          }}
        />
      )}
    </div>
  )
}

// ---- Kinds, guide, chips --------------------------------------------------

type Kind = 'all' | 'own' | 'about' | 'events'
const KINDS: { key: Kind; label: string; hint: string; pick: (d: ScanResult) => ScanItem[] }[] = [
  { key: 'all', label: 'Everything', hint: 'All news found, newest first. Upcoming events have their own tab.', pick: (d) => d.items },
  { key: 'own', label: 'Their own posts', hint: "Posts from the organizations' own websites and news feeds.", pick: (d) => d.items.filter((i) => i.channel !== 'mentions') },
  { key: 'about', label: 'News about them', hint: 'Articles other outlets (newspapers, TV, trade press) wrote that mention these organizations, found through Bing News.', pick: (d) => d.items.filter((i) => i.channel === 'mentions') },
  { key: 'events', label: 'Upcoming events', hint: 'Events that have not happened yet, soonest first.', pick: (d) => d.events },
]

/** The three steps, always on screen so the page explains itself. */
function Guide() {
  const steps = [
    { icon: Newspaper, title: 'Browse', body: 'Pick an organization or a date. Click a headline to read the whole article.' },
    { icon: CheckSquare, title: 'Choose', body: `Press "Write a story from this" on one article, or tick up to ${MAX_PICK} about the same topic.` },
    { icon: Sparkles, title: 'Get a draft', body: 'The AI writes an original story in the background (1–2 min). It lands in the Potomac24 News Review for you to check.' },
  ]
  return (
    <ol className="grid gap-px border-b border-line-soft bg-line-soft sm:grid-cols-3">
      {steps.map((st, n) => (
        <li key={st.title} className="flex gap-3 bg-panel px-4 py-3 sm:px-5">
          <span className="grid size-6 shrink-0 place-items-center rounded-md bg-accent/12 font-mono text-[0.6875rem] text-accent">{n + 1}</span>
          <div className="min-w-0">
            <p className="flex items-center gap-1.5 text-sm font-medium"><st.icon className="size-3.5 text-faint" />{st.title}</p>
            <p className="mt-0.5 text-xs text-muted">{st.body}</p>
          </div>
        </li>
      ))}
    </ol>
  )
}

function OrgChip({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count: number }) {
  return (
    <Tip
      tip={{
        title: label === 'All' ? 'All organizations' : label,
        description: label === 'All' ? `Show all ${count} matching news items.` : `Filter to ${count} item${count === 1 ? '' : 's'} for ${label}.`,
      }}
    >
      <button
        onClick={onClick}
        aria-pressed={active}
        className={clsx(
          'max-w-full truncate rounded-lg border px-2.5 py-1 text-xs transition-colors',
          active ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line-soft text-muted hover:border-line hover:text-ink',
        )}
      >
        {label} <span className="ml-0.5 font-mono text-[0.625rem] text-faint">{count}</span>
      </button>
    </Tip>
  )
}

// ---- Year → month → day timeline -----------------------------------------

type PickProps = { picked: Map<string, ScanItem>; onPick: (i: ScanItem) => void; onWriteOne: (i: ScanItem) => void }

function Timeline({ items, expandAll, picked, onPick, onWriteOne }: { items: ScanItem[]; expandAll: boolean } & PickProps) {
  const { years, undated } = useMemo(() => groupByDate(items), [items])
  // Open the first (latest) year and month; the rest show their counts until clicked.
  const [open, setOpen] = useState<Set<string>>(() =>
    expandAll ? new Set(years.flatMap((y) => [y.key, ...y.months.map((m) => m.key)]).concat('undated')) : new Set(years[0] ? [years[0].key, years[0].months[0].key] : ['undated']),
  )
  const toggle = (k: string) => setOpen((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })

  return (
    <div className="divide-y divide-line-soft">
      {years.map((y) => (
        <section key={y.key}>
          <GroupHeader level="year" open={open.has(y.key)} onClick={() => toggle(y.key)} label={String(y.year)} count={y.count}
            hint={y.months.map((m) => m.label.slice(0, 3)).join(' · ')} />
          {open.has(y.key) && (
            <div className="pb-2">
              {y.months.map((m) => (
                <div key={m.key}>
                  <GroupHeader level="month" open={open.has(m.key)} onClick={() => toggle(m.key)} label={`${m.label} ${y.year}`} count={m.count}
                    hint={plural(m.days.length, 'day')} />
                  {open.has(m.key) && m.days.map((d) => (
                    <div key={d.key} className="px-4 pb-2 sm:px-5 sm:pl-14">
                      <div className="flex items-center gap-2 py-2 font-mono text-[0.6875rem] uppercase tracking-[0.12em] text-faint">
                        <CalendarDays className="size-3.5" /> {dayHeading(d.date)} <span className="normal-case tracking-normal">· {d.items.length}</span>
                      </div>
                      <ul className="divide-y divide-line-soft rounded-xl border border-line-soft">
                        {d.items.map((i) => <ScanRow key={i.url} item={i} picked={picked} onPick={onPick} onWriteOne={onWriteOne} />)}
                      </ul>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </section>
      ))}
      {undated.length > 0 && (
        <section>
          <GroupHeader level="year" open={open.has('undated')} onClick={() => toggle('undated')} label="No date given" count={undated.length}
            hint="the feed or page didn't say when these were published" />
          {open.has('undated') && (
            <ul className="mx-4 mb-4 divide-y divide-line-soft rounded-xl border border-line-soft sm:mx-5">
              {undated.map((i) => <ScanRow key={i.url} item={i} picked={picked} onPick={onPick} onWriteOne={onWriteOne} />)}
            </ul>
          )}
        </section>
      )}
    </div>
  )
}

function GroupHeader({ level, open, onClick, label, count, hint }: { level: 'year' | 'month'; open: boolean; onClick: () => void; label: string; count: number; hint?: string }) {
  const Icon = open ? ChevronDown : ChevronRight
  return (
    <Tip
      block
      tip={{
        title: open ? `Collapse ${label}` : `Expand ${label}`,
        description: `${count} item${count === 1 ? '' : 's'} in ${label}${hint ? ` (${hint})` : ''}.`,
      }}
    >
      <button
        onClick={onClick}
        aria-expanded={open}
        className={clsx(
          'flex w-full items-center gap-2 px-4 text-left transition-colors hover:bg-panel-2/40 sm:px-5',
          level === 'year' ? 'py-3' : 'py-2 pl-8 sm:pl-10',
        )}
      >
        <Icon className="size-4 shrink-0 text-faint" />
        <span className={level === 'year' ? 'display text-xl font-semibold' : 'text-sm font-semibold'}>{label}</span>
        <span className="rounded-md bg-panel-2 px-1.5 py-0.5 font-mono text-[0.6875rem] text-muted">{count}</span>
        {hint && !open && <span className="truncate text-xs text-faint">{hint}</span>}
      </button>
    </Tip>
  )
}

function ScanRow({ item, picked, onPick, onWriteOne }: { item: ScanItem } & PickProps) {
  const [open, setOpen] = useState(false)
  const iso = itemDate(item)
  const time = iso && !isDateOnly(iso) ? timeLabel.format(new Date(iso)) : null
  const isPicked = picked.has(item.url)
  const full = !isPicked && picked.size >= MAX_PICK
  const outlet = outletFor(item)
  return (
    <li className={clsx(isPicked && 'bg-accent/[0.06]')}>
      <div className="flex items-start">
        <Tip
          disabled={full}
          className="self-stretch"
          tip={{
            title: isPicked ? 'Remove from story' : 'Use in a story',
            description: isPicked ? 'Untick this article from your writing selection.' : 'Pick this article so the AI can draft a story from it.',
            disabledReason: `You can pick up to ${MAX_PICK} articles for one story. Untick one first.`,
          }}
        >
          <label className={clsx('grid shrink-0 place-items-center self-stretch pl-3 pr-1 sm:pl-4', full ? 'cursor-not-allowed' : 'cursor-pointer')}>
            <input
              type="checkbox"
              className="size-4 accent-[var(--c-accent)]"
              checked={isPicked}
              disabled={full}
              onChange={() => onPick(item)}
              aria-label={`Use "${item.title}" in a story`}
            />
          </label>
        </Tip>
        <Tip
          tip={{
            title: open ? 'Collapse article' : 'Read full article',
            description: open ? 'Hide the article reader.' : `Load and inspect the full text from ${host(item.url)}.`,
          }}
        >
          <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex min-w-0 flex-1 gap-3 px-2 py-2.5 text-left transition-colors hover:bg-panel-2/40 sm:pr-4">
            {item.image_url && <SafeImg src={item.image_url} alt="" className="size-12 shrink-0 rounded-md object-cover" />}
            <div className="min-w-0 flex-1">
              <p className={clsx('text-sm', open ? 'font-medium text-accent' : 'line-clamp-2')}>{item.title}</p>
              <p className="mt-1 flex min-w-0 items-center gap-1.5 text-[0.6875rem] text-faint">
                <KindBadge item={item} />
                {item.article_id && (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded bg-success/12 px-1.5 py-px text-success">
                    <FileCheck2 className="size-3" /> Draft written
                  </span>
                )}
                <span className="truncate font-mono">
                  {time && <>{time} · </>}
                  {outlet !== item.org_name ? <>by <span className="text-muted">{outlet}</span></> : host(item.url)}
                </span>
              </p>
              {!open && item.summary && <p className="mt-1 line-clamp-1 text-xs text-muted">{item.summary}</p>}
            </div>
            <ChevronDown className={clsx('mt-0.5 size-4 shrink-0 text-faint transition-transform', open && 'rotate-180')} />
          </button>
        </Tip>
      </div>
      {open && <ArticleReader item={item} isPicked={isPicked} canPick={!full} onPick={() => onPick(item)} onWriteOne={picked.size === 0 ? () => onWriteOne(item) : undefined} />}
    </li>
  )
}

function ArticleReader({ item, isPicked, canPick, onPick, onWriteOne }: { item: ScanItem; isPicked: boolean; canPick: boolean; onPick: () => void; onWriteOne?: () => void }) {
  const read = useQuery({ queryKey: ['read-article', item.url], queryFn: () => api.readArticle(item.url), staleTime: Infinity, retry: false })
  const doc = read.data
  const unreadable = read.isError || (doc && !doc.ok)
  return (
    <div className="border-t border-line-soft bg-panel-2/20 px-3 py-4 sm:px-6">
      {read.isLoading ? (
        <div className="space-y-2">
          <p className="text-xs text-faint">Pulling the full article from {host(item.url)}…</p>
          {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-4" />)}
        </div>
      ) : doc?.ok && doc.text ? (
        <article className="max-w-3xl">
          {doc.title && <h4 className="display text-lg font-semibold">{doc.title}</h4>}
          <p className="mt-1 text-xs text-faint">
            {[doc.author, doc.published_at && new Date(doc.published_at).toLocaleDateString(undefined, { dateStyle: 'long' }), host(item.url)].filter(Boolean).join(' · ')}
          </p>
          {doc.image_url && <SafeImg src={doc.image_url} alt="" className="mt-3 max-h-72 w-full rounded-lg object-cover" />}
          <div className="mt-3 max-h-[28rem] space-y-3 overflow-y-auto pr-2 text-sm leading-relaxed">
            {doc.text.split(/\n+/).filter(Boolean).map((p, n) => <p key={n}>{p}</p>)}
          </div>
        </article>
      ) : (
        <div className="text-sm">
          <p className="flex items-center gap-2 text-muted"><CircleAlert className="size-4 text-accent" /> {doc?.error ?? (read.error as Error | null)?.message ?? "Couldn't read this page."}</p>
          {item.summary && <p className="mt-2 text-muted"><span className="text-faint">From the feed:</span> {item.summary}</p>}
          <p className="mt-2 text-xs text-faint">The AI can't write from a page it can't read, so this one would be skipped in a story.</p>
        </div>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        {item.article_id && (
          <Tip tip={{ title: 'Open the draft', description: 'A draft was already written from this article. Open it instead of paying the AI to write it again.' }}>
            <Link to={`/review/${item.article_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-[0.8125rem] font-medium text-on-accent hover:bg-accent-hover">
              <FileCheck2 className="size-4" /> Open the draft
            </Link>
          </Tip>
        )}
        {onWriteOne && (
          <Button
            size="sm"
            variant={item.article_id ? 'outline' : 'primary'}
            icon={<Sparkles className="size-4" />}
            disabled={!!unreadable}
            tip={{ title: 'Write a story from this', description: 'Draft an original story from this article alone.', effect: 'ai' }}
            disabledReason={unreadable ? "This page has no readable text, so it can't be used." : undefined}
            onClick={onWriteOne}
          >
            Write a story from this
          </Button>
        )}
        <Button
          size="sm"
          variant={isPicked || onWriteOne ? 'outline' : 'primary'}
          icon={<CheckSquare className="size-4" />}
          disabled={!isPicked && (!canPick || !!unreadable)}
          tip={{
            title: isPicked ? 'Remove from selection' : onWriteOne ? 'Combine with other articles' : 'Add to this story',
            description: isPicked ? 'Untick this article from your writing list.' : 'Select this article to synthesize alongside other outlets.',
          }}
          disabledReason={!isPicked && unreadable ? "This page has no readable text, so it can't be used." : !isPicked && !canPick ? `Up to ${MAX_PICK} articles per story.` : undefined}
          onClick={onPick}
        >
          {isPicked ? 'Picked · remove' : onWriteOne ? 'Combine with other articles' : 'Add to this story'}
        </Button>
        <Tip tip={{ title: 'Open original page', description: `Open ${host(item.url)} in a new tab.` }}>
          <a href={item.url} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-panel px-3 text-[0.8125rem] text-ink hover:bg-panel-2">
            Open original <ExternalLink className="size-3.5" />
          </a>
        </Tip>
        {read.isError && (
          <Button size="sm" variant="ghost" tip={{ title: 'Retry reading', description: 'Try fetching the article text again.' }} onClick={() => read.refetch()}>
            Try again
          </Button>
        )}
      </div>
    </div>
  )
}

// ---- Pick bar and writer --------------------------------------------------

function PickBar({ picked, onClear, onWrite }: { picked: Map<string, ScanItem>; onClear: () => void; onWrite: () => void }) {
  const outlets = new Set([...picked.values()].map(outletFor)).size
  // Portalled: the Card's backdrop blur would otherwise pin a "fixed" bar to the card instead of the screen.
  return createPortal(
    <div className="fixed inset-x-0 bottom-0 z-30 flex justify-center px-4 pb-4">
      <div className="flex w-full max-w-3xl flex-wrap items-center gap-3 rounded-2xl border border-line bg-panel px-4 py-3 shadow-2xl motion-safe:animate-dialog-in">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">
            {plural(picked.size, 'article')} picked
            <span className="font-normal text-muted"> · {plural(outlets, 'outlet')}</span>
          </p>
          <p className="text-xs text-faint">
            {outlets < 2 ? 'Tip: add the same news from another outlet so the AI can cross-check facts.' : `Up to ${MAX_PICK} articles per story.`}
          </p>
        </div>
        <Button size="sm" variant="ghost" tip={{ title: 'Clear selection', description: 'Untick all picked articles.' }} onClick={onClear}>Clear</Button>
        <Button
          size="sm"
          variant="primary"
          icon={<Sparkles className="size-3.5" />}
          tip={{ title: 'Write a story', description: 'Configure tone and notes to draft an original story in the background.', effect: 'ai' }}
          onClick={onWrite}
        >
          Write a story
        </Button>
      </div>
    </div>,
    document.body,
  )
}

function WriteDialog({
  picked,
  onRemove,
  onClose,
  onDone,
}: {
  picked: Map<string, ScanItem>
  onRemove: (i: ScanItem) => void
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const ref = useRef<HTMLDialogElement>(null)
  const [tone, setTone] = useState<Tone>('neutral')
  const [note, setNote] = useState('')
  const items = [...picked.values()]
  // A draft from the same articles already exists: offer it instead of writing (and paying for) it again.
  const [existing, setExisting] = useState<{ id: number; message: string } | null>(null)

  const write = useMutation({
    mutationFn: (force: boolean) =>
      api.composePicked({
        force,
        items: items.map((i) => ({
          url: i.url,
          title: i.title,
          outlet: outletFor(i),
          feed_url: i.feed_url,
          category: i.category,
          summary: i.summary,
          published_at: i.published_at,
          image_url: i.image_url,
        })),
        tone,
        note: note.trim() || undefined,
      }),
    onSuccess: () => {
      toast.success('Writing started. Carry on with anything else.', {
        description: "It takes 1–2 minutes. You'll get a message when it's ready, and the Potomac24 News Review shows its progress.",
        action: { label: 'See progress', onClick: () => navigate('/queue') },
        duration: 8000,
      })
      qc.invalidateQueries({ queryKey: ['draft-jobs'] })
      onDone()
    },
    // The dialog stays open with the picks intact, so the editor can just try again.
    onError: (e: Error) => {
      if (e instanceof ApiError && e.status === 409 && typeof e.data?.article_id === 'number') {
        setExisting({ id: e.data.article_id, message: e.message })
        return
      }
      toast.error("Writing didn't start", { description: friendlyAiError(e.message) })
    },
  })

  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  useEffect(() => {
    if (picked.size === 0) onClose() // every article was removed from inside the dialog
  }, [picked.size, onClose])

  const close = () => {
    if (!write.isPending) onClose()
  }

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
      aria-labelledby="write-title"
      className="m-auto w-[min(36rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      <div className="p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="write-title" className="display text-xl font-semibold leading-tight">Write a story from {plural(items.length, 'article')}</h2>
            <p className="mt-1 text-sm text-muted">
              The AI reads each article in full, pulls out the facts, and writes one original draft that credits these outlets. Pages it
              can't read are left out. It runs in the background (1–2 minutes), so you can keep working. Nothing is published until you approve it.
            </p>
          </div>
          <Button
            size="sm"
            variant="ghost"
            aria-label="Close"
            onClick={close}
            disabled={write.isPending}
            tip={{ title: 'Close dialog', description: 'Return without starting background writing.', shortcut: 'Esc' }}
            disabledReason="Starting background job…"
            icon={<X className="size-4" />}
          />
        </div>

        <ul className="mt-4 max-h-56 divide-y divide-line-soft overflow-y-auto rounded-xl border border-line-soft">
          {items.map((i) => (
            <li key={i.url} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className="size-2 shrink-0 rounded-full" style={{ background: inkForName(outletFor(i)) }} />
              <span className="w-28 shrink-0 truncate text-xs text-muted">{outletFor(i)}</span>
              <Tip tip={{ title: i.title, description: outletFor(i) }}>
                <span className="min-w-0 flex-1 truncate">{i.title}</span>
              </Tip>
              <Tip
                disabled={write.isPending}
                tip={{
                  title: 'Remove article',
                  description: `Exclude "${i.title}" from this draft.`,
                  disabledReason: 'Starting background job…',
                }}
              >
                <button
                  className="shrink-0 rounded p-1 text-faint hover:bg-panel-2 hover:text-ink disabled:opacity-50"
                  aria-label={`Remove "${i.title}"`}
                  disabled={write.isPending}
                  onClick={() => onRemove(i)}
                >
                  <X className="size-3.5" />
                </button>
              </Tip>
            </li>
          ))}
        </ul>

        <div className="mt-4 space-y-3">
          <Field label="Style">
            <Select
              value={tone}
              onChange={(e) => setTone(e.target.value as Tone)}
              disabled={write.isPending}
              tip={{ title: 'Writing style', description: 'Choose length and voice for the generated story.' }}
            >
              <option value="neutral">Neutral news story</option>
              <option value="explanatory">Explainer (why it matters)</option>
              <option value="brief">Brief (250–350 words)</option>
              <option value="detailed">Detailed (900–1,000 words)</option>
            </Select>
          </Field>
          <Field label="Note to the writer (optional)" hint="E.g. which angle to lead with, or what matters to Potomac24 readers.">
            <Textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              maxLength={500}
              placeholder="Lead with what this means for Maryland startups"
              disabled={write.isPending}
            />
          </Field>
        </div>

        {existing && (
          <div role="alert" className="mt-5 rounded-xl border border-accent/40 bg-accent/5 p-4 text-sm">
            <p className="flex items-center gap-2 font-medium"><FileCheck2 className="size-4 text-accent" /> Already written</p>
            <p className="mt-1 text-muted">{existing.message}</p>
          </div>
        )}

        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-end">
          <Button
            variant="ghost"
            onClick={close}
            disabled={write.isPending}
            tip={{ title: 'Cancel', description: 'Close this dialog without queuing a story.' }}
          >
            Cancel
          </Button>
          {existing ? (
            <>
              <Button
                variant="outline"
                loading={write.isPending}
                icon={<Sparkles className="size-4" />}
                tip={{ title: 'Write again', description: 'Pay the AI to write a new version anyway. The existing draft stays in the Potomac24 News Review.', effect: 'ai' }}
                onClick={() => write.mutate(true)}
              >
                {write.isPending ? 'Starting…' : 'Write again'}
              </Button>
              <Button
                variant="primary"
                disabled={write.isPending}
                icon={<FileCheck2 className="size-4" />}
                tip={{ title: 'Open the draft', description: 'Go to the draft already written from these articles. No AI cost.' }}
                disabledReason="Starting background job…"
                onClick={() => navigate(`/review/${existing.id}`)}
              >
                Open the draft
              </Button>
            </>
          ) : (
            <Button
              variant="primary"
              loading={write.isPending}
              icon={<Sparkles className="size-4" />}
              tip={{ title: 'Write story', description: 'Queue background AI generation from the picked articles.', effect: 'ai' }}
              onClick={() => write.mutate(false)}
            >
              {write.isPending ? 'Starting…' : 'Write story'}
            </Button>
          )}
        </div>
      </div>
    </dialog>
  )
}

/** Whose words these are: the organization's own post, another outlet's article about it, or an event. */
function KindBadge({ item }: { item: ScanItem }) {
  const about = item.channel === 'mentions'
  const event = !!item.event_start
  const desc = about
    ? `An article by ${host(item.url)} that mentions ${item.org_name}.`
    : event
      ? `An event listed by ${item.org_name}.`
      : `Posted by ${item.org_name} itself.`
  const label = about ? `About ${item.org_name}` : event ? `Event · ${item.org_name}` : item.org_name
  return (
    <Tip tip={{ title: label, description: desc }}>
      <span
        className={clsx(
          'max-w-[60%] shrink-0 truncate rounded px-1.5 py-0.5 text-[0.625rem] font-medium',
          about ? 'bg-info/10 text-info' : event ? 'bg-success/10 text-success' : 'bg-accent/10 text-accent',
        )}
      >
        {label}
      </span>
    </Tip>
  )
}
