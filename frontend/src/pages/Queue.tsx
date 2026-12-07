import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { LayoutGrid, Newspaper, Search, ShieldAlert, ShieldCheck, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { DraftJobsPanel } from '../components/DraftJobs'
import { RunButton } from '../components/RunButton'
import { Tip } from '../components/Tooltip'
import { Button, Empty, Input, OriginalityMeter, PageHeader, SafeImg, Skeleton, StatusPill } from '../components/ui'
import { api } from '../lib/api'
import { CATEGORIES, categoryMeta } from '../lib/categories'
import { ago } from '../lib/format'
import { inkForName } from '../lib/ink'
import type { ArticleCard, ArticleStatus } from '../lib/types'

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
    if (next.page && next.page > 1) p.page = String(next.page)
    setParams(p)
    if (next.page) window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  const list = useQuery({
    queryKey: ['articles', status, category, q, page],
    queryFn: () => api.articles({ status: status || undefined, category: category || undefined, q, page, size: 24 }),
    placeholderData: keepPreviousData,
  })
  const counts = list.data?.counts ?? {}
  const catCounts = list.data?.category_counts ?? {}
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0)
  const inStatus = Object.values(catCounts).reduce((a, b) => a + b, 0)
  const pages = list.data ? Math.ceil(list.data.total / list.data.size) : 1

  return (
    <div>
      <PageHeader eyebrow="Review queue" title={category ? `${category} drafts` : 'Drafts'} actions={<RunButton />}>
        AI-written stories wait here until you approve them. Nothing is published automatically.
      </PageHeader>

      <DraftJobsPanel />

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line-soft bg-panel p-1">
          {TABS.map((t) => {
            const n = t.key ? counts[t.key] ?? 0 : total
            const active = status === t.key
            return (
              <Tip key={t.label} tip={{ title: `${t.label} drafts`, description: `${t.desc} (${n} total)` }}>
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

      {list.isLoading ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-96" />)}
        </div>
      ) : list.data && list.data.items.length === 0 ? (
        <Empty
          icon={<Newspaper className="size-6" />}
          title={q ? 'No drafts match that search' : category ? `No ${category} drafts here` : status === 'draft' ? 'Desk is clear' : 'Nothing here yet'}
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
              ? 'Scan sources and pick headlines to write a story now (Potomac24 news or Sources page), or wait for the hourly automatic check.'
              : 'Try another tab or search term.'}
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

function DraftCard({ a, i }: { a: ArticleCard; i: number }) {
  const topic = categoryMeta(a.category)
  return (
    <motion.div className="min-w-0" initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(i, 8) * 0.04, duration: 0.35 }}>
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
          <p className="mt-2 font-mono text-[0.625rem] text-faint">{ago(a.created_at)}</p>
        </div>
      </Link>
    </motion.div>
  )
}
