import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowUpRight, ChevronDown, KeyRound } from 'lucide-react'
import { motion } from 'motion/react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { PipelineStepper } from '../components/PipelineStepper'
import { RunButton } from '../components/RunButton'
import { Tip } from '../components/Tooltip'
import { Card, Eyebrow, HealthDot, SafeImg, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { categoryMeta } from '../lib/categories'
import { ago, clock, duration, pct, plural } from '../lib/format'
import { usePalette } from '../lib/theme'
import type { Dashboard as DashboardData, Health, Run } from '../lib/types'

export function Dashboard() {
  const q = useQuery({
    queryKey: ['dashboard'],
    queryFn: api.dashboard,
    refetchInterval: (query) => (query.state.data?.runs[0]?.status === 'running' ? 3000 : 30_000),
  })
  // Computed once per visit (a render-time `new Date()` is impure and blocks React Compiler optimizations).
  const [today] = useState(() => new Date().toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' }))
  if (q.isLoading || !q.data) return <DashboardSkeleton error={q.error?.message} />
  const d = q.data
  const latest = d.runs[0]
  const running = latest?.status === 'running'

  return (
    <div className="space-y-6">
      <section className="flex flex-wrap items-end justify-between gap-6 pb-2">
        <div>
          <Eyebrow>
            {today} · Editor's desk
          </Eyebrow>
          <motion.h1
            initial={{ opacity: 0, y: 12 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.5, ease: [0.2, 0.7, 0.2, 1] }}
            className="display mt-3 text-5xl font-bold leading-[0.95] sm:text-7xl"
          >
            <span className="text-accent">{d.articles.draft}</span> {d.articles.draft === 1 ? 'draft' : 'drafts'}
            <br className="hidden sm:block" /> waiting on the desk
          </motion.h1>
          <p className="mt-4 max-w-xl text-muted">
            {plural(d.raw_today, 'wire item')} pulled in the last 24 hours from {plural(d.sources.active, 'active source')}.{' '}
            {d.stories.multi_source_today > 0 && (
              <>
                <span className="text-ink">{plural(d.stories.multi_source_today, 'story', 'stories')}</span> confirmed by two or more outlets.
              </>
            )}
          </p>
        </div>
        <div className="flex flex-col items-start gap-2 sm:items-end">
          <div className="flex gap-2">
            {d.articles.draft > 0 && (
              <Tip tip={{ title: 'Open review queue', description: 'Inspect, edit, fact-check, and approve waiting drafts.' }}>
                <Link
                  to="/queue"
                  className="inline-flex h-10 items-center gap-2 rounded-lg border border-line bg-panel-2/60 px-4 text-sm font-medium hover:border-faint"
                >
                  Start reviewing <ArrowUpRight className="size-4" />
                </Link>
              </Tip>
            )}
            <RunButton running={running} />
          </div>
          <span className="font-mono text-[0.6875rem] text-faint">
            {running
              ? `Run #${latest.id} in progress · ${duration(latest.started_at, null)}`
              : d.auto_news
                ? `Next scheduled pull ${clock(d.next_run_at)} · hourly`
                : 'Automatic news is off · news comes in only when you press a button'}
          </span>
        </div>
      </section>

      {!d.providers.gemini_web && !d.providers.gemini && !d.providers.groq && !d.providers.freemodel && !d.providers.bynara && !d.providers.tokenharbor && !d.providers.openrouter && <KeysBanner />}

      <Card className="p-1">
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3">
          <div className="flex items-center gap-3">
            <Eyebrow>Automatic collection</Eyebrow>
            {latest && <RunStatus run={latest} />}
          </div>
          {latest && (
            <span className="font-mono text-[0.6875rem] text-faint">
              #{latest.id} · {latest.trigger} · started {ago(latest.started_at)}
              {latest.finished_at && ` · took ${duration(latest.started_at, latest.finished_at)}`}
            </span>
          )}
        </div>
        <PipelineStepper run={latest} />
        {latest?.errors && latest.errors.length > 0 && <RunIssues run={latest} />}
      </Card>

      <div className="grid gap-6 xl:grid-cols-3">
        <Card className="p-5 xl:col-span-2">
          <div className="flex items-center justify-between">
            <div>
              <Eyebrow>Last 24 hours</Eyebrow>
              <h2 className="display mt-1 text-xl font-semibold">Wire intake vs. drafts written</h2>
            </div>
            <div className="flex gap-4 text-xs text-muted">
              <Legend color="var(--c-info)" label="Wire items" />
              <Legend color="var(--c-accent)" label="Drafts" />
            </div>
          </div>
          <IntakeChart series={d.series} />
        </Card>

        <Card className="p-5">
          <Eyebrow>Waiting for review</Eyebrow>
          <div className="mt-3 divide-y divide-line-soft">
            {d.latest_drafts.length === 0 && <p className="py-6 text-sm text-muted">No drafts yet. New drafts appear here once the hourly collection drafts them, or when you write one from a scan on the Sources page.</p>}
            {d.latest_drafts.map((a) => (
              <Link key={a.id} to={`/review/${a.id}`} className="group flex items-center gap-3 py-3">
                <div className="size-12 shrink-0 overflow-hidden rounded-lg bg-panel-2">
                  {a.image_url && <SafeImg src={a.image_url} alt="" className="size-full object-cover" loading="lazy" />}
                </div>
                <div className="min-w-0">
                  <p className="line-clamp-2 text-sm leading-snug group-hover:text-accent">{a.headline}</p>
                  <p className="mt-0.5 font-mono text-[0.6875rem] text-faint">{ago(a.created_at)}</p>
                </div>
              </Link>
            ))}
          </div>
        </Card>
      </div>

      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-4">
        <Stat label="Approved" value={d.articles.approved} sub={`${d.articles.published} published · ${d.articles.rejected} rejected`} />
        <Stat label="Open stories" value={d.stories.open} sub="being tracked across outlets" />
        <Stat label="Avg. originality" value={pct(d.avg_originality)} sub="wording not found in any source" />
        <SourcesHealth d={d} />
      </div>

      <div className="grid gap-6 xl:grid-cols-3">
        <TopicsCard categories={d.categories} />
        <div className="min-w-0 xl:col-span-2"><RecentRuns runs={d.runs} /></div>
      </div>
    </div>
  )
}

function IntakeChart({ series }: { series: DashboardData['series'] }) {
  const p = usePalette()
  const tick = { fill: p.faint, fontSize: 11, fontFamily: 'JetBrains Mono' }
  // Label hours in the editor's own timezone (the API sends ISO times; older APIs only a UTC "HH:00").
  const localHour = (at?: string, fallback?: string) =>
    at ? new Date(at).toLocaleTimeString([], { hour: 'numeric' }) : fallback ?? ''
  const data = series.map((s) => ({ ...s, label: localHour(s.at, s.hour) }))
  return (
    <div className="mt-4 h-60">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 8, right: 4, left: -24, bottom: 0 }}>
          <defs>
            <linearGradient id="gFetched" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={p.info} stopOpacity={0.3} />
              <stop offset="100%" stopColor={p.info} stopOpacity={0} />
            </linearGradient>
            <linearGradient id="gGenerated" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={p.accent} stopOpacity={0.35} />
              <stop offset="100%" stopColor={p.accent} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid stroke={p.lineSoft} vertical={false} />
          <XAxis dataKey="label" tick={tick} tickLine={false} axisLine={false} interval={3} />
          <YAxis allowDecimals={false} tick={tick} tickLine={false} axisLine={false} />
          <Tooltip
            contentStyle={{ background: p.panel, border: `1px solid ${p.line}`, borderRadius: 10, fontSize: 12, color: p.ink }}
            labelStyle={{ color: p.muted, fontFamily: 'JetBrains Mono' }}
            cursor={{ stroke: p.line }}
          />
          <Area type="monotone" dataKey="fetched" name="Wire items" stroke={p.info} strokeWidth={2} fill="url(#gFetched)" />
          <Area type="monotone" dataKey="generated" name="Drafts" stroke={p.accent} strokeWidth={2} fill="url(#gGenerated)" />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}

function TopicsCard({ categories }: { categories: DashboardData['categories'] }) {
  const max = Math.max(1, ...categories.map((c) => c.count))
  return (
    <Card className="p-5">
      <Eyebrow>Drafts by topic</Eyebrow>
      {categories.length === 0 ? (
        <p className="mt-3 text-sm text-muted">Topics appear here once drafts are written.</p>
      ) : (
        <ul className="mt-4 space-y-2.5">
          {categories.map((c) => {
            const meta = categoryMeta(c.name)
            return (
              <li key={c.name}>
                <Link to={`/queue?status=&category=${encodeURIComponent(c.name)}`} className="group flex items-center gap-3 text-sm">
                  <meta.icon className="size-4 shrink-0 text-faint group-hover:text-accent" />
                  <span className="w-24 shrink-0 truncate group-hover:text-accent">{c.name}</span>
                  <span className="h-2 flex-1 overflow-hidden rounded-full bg-panel-2">
                    <span className="block h-full rounded-full bg-accent/70" style={{ width: `${(c.count / max) * 100}%` }} />
                  </span>
                  <span className="w-6 text-right font-mono text-xs text-muted">{c.count}</span>
                </Link>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

function KeysBanner() {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-accent/30 bg-accent/[0.06] p-4 text-sm">
      <KeyRound className="mt-0.5 size-4 shrink-0 text-accent" />
      <div>
        <p className="font-medium text-ink">Add an AI key to start writing drafts</p>
        <p className="mt-0.5 text-muted">
          NewsAI is collecting and matching stories, but needs <code className="font-mono text-accent">GEMINI_API_KEYS</code> or{' '}
          <code className="font-mono text-accent">GROQ_API_KEYS</code> in <code className="font-mono">.env</code> to write them. Both have free tiers.
        </p>
      </div>
    </div>
  )
}

function RunStatus({ run }: { run: Run }) {
  const map = {
    running: ['text-accent', 'Running'],
    success: ['text-success', 'Completed'],
    partial: ['text-accent', 'Completed with issues'],
    failed: ['text-danger', 'Failed'],
  } as const
  const [cls, label] = map[run.status]
  return <span className={clsx('font-mono text-[0.6875rem] uppercase tracking-wider', cls)}>● {label}</span>
}

function RunIssues({ run }: { run: Run }) {
  const [open, setOpen] = useState(false)
  const errors = run.errors ?? []
  return (
    <div className="px-4 py-3">
      <Tip tip={{ title: open ? 'Hide run issues' : 'Show run issues', description: 'Inspect any fetch, extraction, or writing errors from this run.' }}>
        <button onClick={() => setOpen(!open)} className="flex items-center gap-1.5 text-xs text-muted hover:text-ink">
          <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
          {plural(errors.length, 'issue')} in this run
        </button>
      </Tip>
      {open && (
        <ul className="mt-3 space-y-1.5 font-mono text-[0.6875rem]">
          {errors.map((e, i) => (
            <li key={i} className="flex gap-3 text-muted">
              <span className="w-16 shrink-0 text-accent">{e.step}</span>
              <span className="w-40 shrink-0 truncate text-faint">{e.source ?? e.url ?? (e.cluster ? `story #${e.cluster}` : '')}</span>
              <span className="min-w-0 break-words">{e.error}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className="size-2 rounded-full" style={{ background: color }} />
      {label}
    </span>
  )
}

function Stat({ label, value, sub }: { label: string; value: string | number; sub: string }) {
  return (
    <Card className="p-5">
      <Eyebrow>{label}</Eyebrow>
      <div className="display mt-2 text-4xl font-bold tabular-nums">{value}</div>
      <p className="mt-1 text-xs text-faint">{sub}</p>
    </Card>
  )
}

function SourcesHealth({ d }: { d: DashboardData }) {
  const order: Health[] = ['ok', 'warning', 'error', 'unknown']
  const total = Math.max(1, d.sources.active)
  const colors: Record<Health, string> = { ok: 'var(--c-success)', warning: 'var(--c-accent)', error: 'var(--c-danger)', unknown: 'var(--c-faint)' }
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <Eyebrow>Source health</Eyebrow>
        <Tip tip={{ title: 'Manage sources', description: 'Add, pause, test, or inspect feeds on the Sources page.' }}>
          <Link to="/sources" className="text-xs text-muted hover:text-accent">Manage</Link>
        </Tip>
      </div>
      <div className="display mt-2 text-4xl font-bold">
        {d.sources.health.ok ?? 0}
        <span className="text-xl text-faint">/{d.sources.active}</span>
      </div>
      <div className="mt-3 flex h-1.5 overflow-hidden rounded-full bg-line">
        {order.map((h) => (
          <span key={h} style={{ width: `${((d.sources.health[h] ?? 0) / total) * 100}%`, background: colors[h] }} />
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[0.6875rem] text-faint">
        {order.filter((h) => d.sources.health[h]).map((h) => (
          <span key={h} className="flex items-center gap-1.5"><HealthDot health={h} /> {d.sources.health[h]} {h}</span>
        ))}
      </div>
    </Card>
  )
}

function RecentRuns({ runs }: { runs: Run[] }) {
  if (!runs.length) return null
  return (
    <Card className="overflow-hidden">
      <div className="px-5 pt-5"><Eyebrow>Recent runs</Eyebrow></div>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead>
            <tr className="border-y border-line-soft text-left font-mono text-[0.6875rem] uppercase tracking-wider text-faint">
              <th className="px-5 py-2 font-normal">Run</th>
              <th className="px-3 py-2 font-normal">Started</th>
              <th className="px-3 py-2 font-normal">Duration</th>
              <th className="px-3 py-2 font-normal">New items</th>
              <th className="px-3 py-2 font-normal">Stories</th>
              <th className="px-3 py-2 font-normal">Drafts</th>
              <th className="px-5 py-2 text-right font-normal">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line-soft">
            {runs.map((r) => (
              <tr key={r.id} className="text-muted">
                <td className="px-5 py-2.5 font-mono text-ink">#{r.id} <span className="text-faint">{r.trigger}</span></td>
                <td className="px-3 py-2.5">{ago(r.started_at)}</td>
                <td className="px-3 py-2.5 font-mono">{duration(r.started_at, r.finished_at)}</td>
                <td className="px-3 py-2.5 font-mono">{r.stats?.scan?.new ?? r.stats?.fetch?.new_articles ?? '—'}</td>
                <td className="px-3 py-2.5 font-mono">{r.stats?.cluster?.new_clusters ?? '—'}</td>
                <td className="px-3 py-2.5 font-mono">{r.stats?.generate?.generated ?? '—'}</td>
                <td className="px-5 py-2.5 text-right"><RunStatus run={r} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function DashboardSkeleton({ error }: { error?: string }) {
  if (error) return <p className="text-danger">Couldn't load the dashboard: {error}</p>
  return (
    <div className="space-y-6">
      <Skeleton className="h-36 w-2/3" />
      <Skeleton className="h-40" />
      <div className="grid gap-6 xl:grid-cols-3"><Skeleton className="h-72 xl:col-span-2" /><Skeleton className="h-72" /></div>
    </div>
  )
}
