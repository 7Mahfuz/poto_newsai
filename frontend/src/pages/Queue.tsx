import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CalendarDays, DownloadCloud, LayoutGrid, Newspaper, Search, ShieldAlert, ShieldCheck, Trash2, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { DraftJobsPanel } from '../components/DraftJobs'
import { RefreshNewsButton, RefreshStatus } from '../components/RefreshNews'
import { SocialPostsButton, SocialStatusCard } from '../components/SocialPosts'
import { SourceBadges } from '../components/SocialBadge'
import { RunButton } from '../components/RunButton'
import { Tip } from '../components/Tooltip'
import { Button, Empty, Input, OriginalityMeter, PageHeader, SafeImg, Skeleton, StatusPill } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { toast } from 'sonner'
import { CATEGORIES, categoryMeta } from '../lib/categories'
import { ago, easternDate, isDateOnly } from '../lib/format'
import { inkForName } from '../lib/ink'
import type { ArticleCard, ArticleStatus } from '../lib/types'

/** Today in the newsroom's time zone (the server counts days in Eastern time too). */
const easternToday = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())

/** The day before a YYYY-MM-DD day. */
const dayBefore = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, day - 1)).toISOString().slice(0, 10)
}

const dayText = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(y, m - 1, day).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', year: 'numeric' })
}

const TABS: { key: ArticleStatus | ''; label: string; desc: string }[] = [
  { key: 'draft', label: 'In review', desc: 'AI-written drafts waiting for your editorial decision.' },
  { key: 'approved', label: 'Approved', desc: 'Signed-off stories ready for publication.' },
  { key: 'published', label: 'Published', desc: 'Stories already marked as published.' },
  { key: 'rejected', label: 'Rejected', desc: 'Declined drafts kept for reference.' },
  { key: '', label: 'All', desc: 'Every story across all editorial statuses.' },
]

export function Queue() {
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') ?? 'draft') as ArticleStatus | ''
  const category = params.get('category') ?? ''
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1)
  // Days: yesterday and today by default. Other days load only when the editor presses Fetch news (load=1 in
  // the URL, so coming back from a draft keeps them).
  const [today, setToday] = useState(easternToday)
  useEffect(() => {
    const t = setInterval(() => setToday(easternToday()), 60_000) // the page left open past midnight moves on
    return () => clearInterval(t)
  }, [])
  const yesterday = dayBefore(today)
  let from = params.get('from') ?? yesterday
  let to = params.get('to') ?? today
  if (from > to) [from, to] = [to, from]
  const onlyToday = from === today && to === today
  const isDefault = from === yesterday && to === today
  const loaded = isDefault || onlyToday || params.get('load') === '1'
  const one = (d: string) => (d === today ? 'today' : d === yesterday ? 'yesterday' : dayText(d))
  const rangeText = isDefault ? 'yesterday and today' : from === to ? one(from) : `${one(from)} – ${one(to)}`
  // The URL is the source of truth for the search (shareable, survives back/forward); the input is
  // debounced into it. A new search starts again from page 1.
  const q = params.get('q') ?? ''
  const [search, setSearch] = useState(q)
  useEffect(() => {
    const next = search.trim()
    if (next === q) return
    const t = setTimeout(() => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev)
          if (next) p.set('q', next)
          else p.delete('q')
          p.delete('page')
          return p
        },
        { replace: true },
      )
    }, 300)
    return () => clearTimeout(t)
  }, [search, q, setParams])

  const go = (next: { status?: string; category?: string; page?: number }) => {
    const p: Record<string, string> = { status: next.status ?? status }
    const c = next.category ?? category
    if (c) p.category = c
    if (q) p.q = q
    if (from !== yesterday) p.from = from
    if (to !== today) p.to = to
    if (!isDefault && !onlyToday && loaded) p.load = '1'
    if (next.page && next.page > 1) p.page = String(next.page)
    setParams(p)
    if (next.page) window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const setDays = (nextFrom: string, nextTo: string, load = false) => {
    setParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        if (nextFrom && nextFrom !== yesterday) p.set('from', nextFrom)
        else p.delete('from')
        if (nextTo && nextTo !== today) p.set('to', nextTo)
        else p.delete('to')
        if (load) p.set('load', '1')
        else p.delete('load')
        p.delete('page')
        return p
      },
      { replace: !load },
    )
  }

  const list = useQuery({
    queryKey: ['articles', status, category, q, page, from, to],
    queryFn: () => api.articles({ status: status || undefined, category: category || undefined, q, page, size: 24, date_from: from, date_to: to }),
    placeholderData: keepPreviousData,
    enabled: loaded,
  })
  const counts = loaded ? list.data?.counts ?? {} : {}
  const catCounts = loaded ? list.data?.category_counts ?? {} : {}
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0)
  const inStatus = Object.values(catCounts).reduce((a, b) => a + b, 0)
  const pages = list.data ? Math.ceil(list.data.total / list.data.size) : 1

  return (
    <div>
      <PageHeader eyebrow="Review queue" title={category ? `${category} drafts` : 'Drafts'} actions={<div className="flex flex-wrap gap-2"><SocialPostsButton from={from} to={to} /><RefreshNewsButton from={from} to={to} rangeText={rangeText} /></div>}>
        AI-written stories wait here until you approve them. Nothing is published automatically.
      </PageHeader>

      <RefreshStatus />
      <SocialStatusCard />
      <DraftJobsPanel />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line-soft bg-panel p-1">
          {TABS.map((t) => {
            const n = !loaded ? '–' : t.key ? counts[t.key] ?? 0 : total
            const active = status === t.key
            return (
              <Tip key={t.label} tip={{ title: `${t.label} drafts`, description: loaded ? `${t.desc} (${n} from ${rangeText})` : `${t.desc} Press Fetch news to load ${rangeText}.` }}>
                <button
                  onClick={() => go({ status: t.key })}
                  className={clsx('relative flex items-center gap-2 rounded-lg px-3.5 py-1.5 text-sm whitespace-nowrap transition-colors', active ? 'text-ink' : 'text-muted hover:text-ink')}
                >
                  {active && <motion.span layoutId="queue-tab" className="absolute inset-0 rounded-lg bg-panel-2" transition={{ type: 'spring', duration: 0.35 }} />}
                  <span className="relative">{t.label}</span>
                  <span className={clsx('relative font-mono text-[0.6875rem]', active ? 'text-accent' : 'text-faint')}>{n}</span>
                </button>
              </Tip>
            )
          })}
        </div>
        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            onKeyDown={(e) => e.key === 'Escape' && setSearch('')}
            placeholder="Search headlines and summaries"
            aria-label="Search drafts"
            className="pl-9 pr-9"
          />
          {search && (
            <Tip tip={{ title: 'Clear search', description: 'Reset the search query filter.', shortcut: 'Esc' }}>
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setSearch('')}
                className="absolute right-2 top-1/2 grid size-6 -translate-y-1/2 place-items-center rounded-md text-faint hover:bg-panel-2 hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            </Tip>
          )}
        </div>
      </div>

      <DayRange today={today} yesterday={yesterday} from={from} to={to} onChange={setDays} />

      {/* Topic filter: counts follow the selected status tab and search */}
      <div className="-mx-4 mb-6 flex gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:px-0" role="group" aria-label="Filter by topic">
        <TopicChip label="All topics" icon={LayoutGrid} count={inStatus} active={!category} onClick={() => go({ category: '' })} />
        {CATEGORIES.map((c) => (
          <TopicChip
            key={c.name}
            label={c.name}
            icon={c.icon}
            count={catCounts[c.name] ?? 0}
            active={category === c.name}
            onClick={() => go({ category: category === c.name ? '' : c.name })}
          />
        ))}
      </div>

      {!loaded ? (
        <Empty
          icon={<CalendarDays className="size-6" />}
          title={`Drafts from ${rangeText}`}
          action={
            <div className="flex flex-wrap justify-center gap-2">
              <Button
                variant="primary"
                icon={<DownloadCloud className="size-4" />}
                onClick={() => setDays(from, to, true)}
                tip={{ title: 'Fetch news', description: `Load the drafts saved for ${rangeText}. They come from the database: nothing is written or paid for again.` }}
              >
                Fetch news
              </Button>
              <Button variant="ghost" onClick={() => setDays(yesterday, today)} tip={{ title: 'Back to yesterday and today', description: "Show yesterday's and today's drafts." }}>
                Back to yesterday and today
              </Button>
            </div>
          }
        >
          The queue opens on yesterday's and today's drafts. Other days load when you ask for them.
        </Empty>
      ) : list.isLoading ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-96" />)}
        </div>
      ) : list.data && list.data.items.length === 0 ? (
        <Empty
          icon={<Newspaper className="size-6" />}
          title={q ? 'No drafts match that search' : category ? `No ${category} drafts here` : status === 'draft' ? `No drafts waiting from ${rangeText}` : `Nothing here from ${rangeText}`}
          action={
            category ? (
              <Button tip={{ title: 'Show all topics', description: 'Clear the active topic filter.' }} onClick={() => go({ category: '' })}>
                Show all topics
              </Button>
            ) : status === 'draft' && !q ? (
              <RunButton />
            ) : undefined
          }
        >
          {category
            ? 'Try another topic or status tab.'
            : status === 'draft' && !q
              ? `Earlier drafts: pick other dates above. New ones: scan sources and pick headlines (Potomac24 news or Sources page), or wait for the hourly automatic check.`
              : 'Try another tab, search term or dates.'}
        </Empty>
      ) : (
        <>
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {list.data?.items.map((a, i) => <DraftCard key={a.id} a={a} i={i} />)}
          </div>
          {pages > 1 && (
            <div className="mt-8 flex items-center justify-center gap-3">
              <Button
                size="sm"
                disabled={page <= 1}
                tip={{ title: 'Previous page', description: 'Go back one page of drafts.' }}
                disabledReason="Already on the first page."
                onClick={() => go({ page: page - 1 })}
              >
                Previous
              </Button>
              <span className="font-mono text-xs text-faint">page {page} of {pages}</span>
              <Button
                size="sm"
                disabled={page >= pages}
                tip={{ title: 'Next page', description: 'Load the next page of drafts.' }}
                disabledReason="Already on the last page."
                onClick={() => go({ page: page + 1 })}
              >
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

function DayRange({ today, yesterday, from, to, onChange }: { today: string; yesterday: string; from: string; to: string; onChange: (from: string, to: string) => void }) {
  const presets = [
    { label: 'Yesterday + today', from: yesterday, desc: "Show the drafts written yesterday and today (Eastern time). This is what the queue opens on, and the days Get social posts reads." },
    { label: 'Today', from: today, desc: 'Show only the drafts written today (Eastern time). Get social posts then reads only today.' },
  ]
  return (
    <div className="mb-4 flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Dates">
      <span className="flex items-center gap-1.5 text-muted"><CalendarDays className="size-4" /> Written</span>
      {presets.map((d) => {
        const on = from === d.from && to === today
        return (
          <Tip key={d.label} tip={{ title: d.label, description: d.desc }}>
            <button
              onClick={() => onChange(d.from, today)}
              aria-pressed={on}
              className={clsx(
                'h-9 rounded-lg border px-3 transition-colors',
                on ? 'border-accent/50 bg-accent/10 font-medium text-ink' : 'border-line bg-panel text-muted hover:text-ink',
              )}
            >
              {d.label}
            </button>
          </Tip>
        )
      })}
      <label className="flex items-center gap-1.5 text-muted">
        from
        <Input type="date" value={from} max={today} onChange={(e) => e.target.value && onChange(e.target.value, to < e.target.value ? e.target.value : to)} className="h-9 w-40" aria-label="From day" />
      </label>
      <label className="flex items-center gap-1.5 text-muted">
        to
        <Input type="date" value={to} min={from} max={today} onChange={(e) => e.target.value && onChange(from, e.target.value)} className="h-9 w-40" aria-label="To day" />
      </label>
      <span className="text-xs text-faint">Eastern time · Refresh news and Get social posts use these dates</span>
    </div>
  )
}

function TopicChip({ label, icon: Icon, count, active, onClick }: { label: string; icon: typeof LayoutGrid; count: number; active: boolean; onClick: () => void }) {
  return (
    <Tip
      tip={{
        title: label === 'All topics' ? 'All topics' : `Topic: ${label}`,
        description: label === 'All topics' ? `Show drafts across every topic (${count}).` : count ? `Filter to ${count} ${label} item${count === 1 ? '' : 's'}.` : `No ${label} drafts in this view.`,
      }}
    >
      <button
        onClick={onClick}
        aria-pressed={active}
        className={clsx(
          'flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-[0.8125rem] transition-colors',
          active ? 'border-accent bg-accent text-on-accent' : 'border-line bg-panel text-muted hover:border-faint hover:text-ink',
          !active && count === 0 && 'opacity-55',
        )}
      >
        <Icon className="size-3.5" />
        {label}
        <span className={clsx('font-mono text-[0.6875rem]', active ? 'opacity-80' : 'text-faint')}>{count}</span>
      </button>
    </Tip>
  )
}

function DeleteDraft({ a }: { a: ArticleCard }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const remove = useMutation({
    mutationFn: () => api.deleteArticle(a.id),
    onSuccess: () => {
      toast.success('Draft deleted', { description: a.headline })
      for (const key of ['articles', 'article-counts', 'dashboard', 'stories', 'desk']) qc.invalidateQueries({ queryKey: [key] })
    },
    onError: (e: Error) => toast.error("Draft wasn't deleted", { description: e.message }),
  })
  const ask = async () => {
    const ok = await confirm({
      title: 'Delete this draft?',
      body: (
        <>
          <span className="font-medium text-ink">{a.headline}</span> will be removed for good. The news it came from stays on the
          Daily desk, where you can have it written again.
        </>
      ),
      confirmLabel: 'Delete draft',
      tone: 'danger',
    })
    if (ok) remove.mutate()
  }
  return (
    // Overlay matching the card's 16:9 image so the button sits at the image's
    // bottom-right corner, clear of the status pill and source badges at the top.
    <div className="pointer-events-none absolute inset-x-0 top-0 z-10 aspect-[16/9]">
      <Tip tip={{ title: 'Delete draft', description: 'Remove this draft for good (you are asked first).' }}>
        <button
          type="button"
          onClick={ask}
          disabled={remove.isPending}
          aria-label={`Delete "${a.headline}"`}
          className="pointer-events-auto absolute bottom-3 right-3 grid size-8 place-items-center rounded-lg bg-canvas/85 text-muted shadow-sm backdrop-blur hover:bg-danger hover:text-white disabled:opacity-50"
        >
          <Trash2 className="size-4" />
        </button>
      </Tip>
    </div>
  )
}

function DraftCard({ a, i }: { a: ArticleCard; i: number }) {
  const topic = categoryMeta(a.category)
  return (
    <motion.div className="relative min-w-0" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 8) * 0.04, duration: 0.35 }}>
      <Link
        to={`/review/${a.id}`}
        className="group flex h-full flex-col overflow-hidden rounded-2xl border border-line-soft bg-panel transition-all duration-200 hover:-translate-y-0.5 hover:border-line hover:shadow-[0_18px_40px_-22px_rgb(0_0_0/0.35)]"
      >
        <div className="relative aspect-[16/9] overflow-hidden bg-panel-2">
          {a.image_url ? (
            <SafeImg src={a.image_url} alt="" loading="lazy" className="size-full object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
          ) : (
            <div className="grid size-full place-items-center text-line"><topic.icon className="size-14" strokeWidth={1.25} /></div>
          )}
          <div className="absolute left-3 top-3"><StatusPill status={a.status} /></div>
          <SourceBadges websiteUrl={a.website_url} posts={a.social_posts} solid className="absolute right-3 top-3 max-w-[60%]" />
        </div>
        <div className="flex flex-1 flex-col p-5">
          <span className="flex items-center gap-1.5 font-mono text-[0.6875rem] uppercase tracking-[0.14em] text-accent">
            <topic.icon className="size-3.5" /> {a.category}
          </span>
          <h3 className="display mt-2 text-xl font-semibold leading-tight group-hover:text-accent">{a.headline}</h3>
          {a.summary && <p className="mt-2 line-clamp-2 text-sm text-muted">{a.summary}</p>}
          <div className="mt-auto flex items-center justify-between gap-3 border-t border-line-soft pt-4">
            <div className="flex min-w-0 items-center gap-2">
              <span className="flex -space-x-1">
                {a.source_names.slice(0, 4).map((n) => (
                  <Tip key={n} tip={{ title: n, description: 'Contributing source outlet.' }}>
                    <span className="size-3 rounded-full ring-2 ring-panel" style={{ background: inkForName(n) }} />
                  </Tip>
                ))}
              </span>
              <span className="truncate text-xs text-muted">{a.source_names.join(' · ')}</span>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              {a.fact_verdict === 'pass' ? (
                <ShieldCheck className="size-4 text-success" aria-label="Fact check passed" />
              ) : a.fact_verdict === 'warn' || a.fact_verdict === 'fail' ? (
                <ShieldAlert className={clsx('size-4', a.fact_verdict === 'fail' ? 'text-danger' : 'text-accent')} aria-label="Fact check issues" />
              ) : null}
              <OriginalityMeter score={a.originality_score} compact />
            </div>
          </div>
          <p className="mt-2 flex flex-wrap gap-x-1.5 font-mono text-[0.625rem] text-faint">
            {a.source_published_at && (
              <>
                {isDateOnly(a.source_published_at) ? (
                  <Tip tip={{ title: 'Source published', description: `${easternDate(a.source_published_at)} — the source gave the date but no time.` }}>
                    <span>Source {easternDate(a.source_published_at)}</span>
                  </Tip>
                ) : (
                  <Tip tip={{ title: 'Source published', description: `${new Date(a.source_published_at).toLocaleString()} — when the newest source story went out.` }}>
                    <span>Source {ago(a.source_published_at)}</span>
                  </Tip>
                )}
                <span aria-hidden>·</span>
              </>
            )}
            <Tip tip={{ title: 'Drafted', description: `${new Date(a.created_at).toLocaleString()} — when NewsAI wrote this draft.` }}>
              <span>Drafted {ago(a.created_at)}</span>
            </Tip>
          </p>
        </div>
      </Link>
      <DeleteDraft a={a} />
    </motion.div>
  )
}
