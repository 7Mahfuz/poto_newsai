/** The dashboard: how the Potomac24 news stands, and Maryland MedTech by section. Nothing else. */
import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowRight, KeyRound, Newspaper } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { OrgCards } from '../components/OrgCards'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, SafeImg, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { ago, clock, plural } from '../lib/format'
import { useOrgChoice } from '../lib/grabOrgs'
import { STREAM } from '../lib/streams'
import type { Dashboard as DashboardData, DashboardNews, MedtechSection, NewsStream } from '../lib/types'

export function Dashboard() {
  const q = useQuery({
    queryKey: ['dashboard'],
    queryFn: api.dashboard,
    refetchInterval: (query) => (query.state.data?.checking ? 10_000 : 60_000),
  })
  // Computed once per visit (a render-time `new Date()` is impure and blocks React Compiler optimizations).
  const [today] = useState(() => new Date().toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' }))
  if (!q.data) return <DashboardSkeleton error={q.error?.message} onRetry={() => q.refetch()} />
  const d = q.data
  return (
    <div className="space-y-12">
      <header>
        <Eyebrow>{today}</Eyebrow>
        <h1 className="display mt-2 text-3xl font-bold sm:text-4xl">Dashboard</h1>
        <p className="mt-2 text-sm text-muted">{checkText(d)}</p>
      </header>

      {!d.ai_ready && <KeysBanner />}

      <NewsSection title="Potomac24 news" stream="p24" news={d.p24}>
        <OrgDraftCards stream="p24" />
      </NewsSection>

      <NewsSection
        title="Maryland MedTech"
        stream="medtech"
        news={d.medtech}
        intro={
          <>
            {plural(d.medtech.people, 'person', 'people')}, {plural(d.medtech.orgs, 'organization')} and {plural(d.medtech.links, 'page')} on the list
            {d.medtech.to_check > 0 && <>, {d.medtech.to_check} more to check</>}.{' '}
            <Link to="/maryland-medtech" className="text-accent hover:underline">Open the list</Link>
          </>
        }
      >
        <MedtechSections sections={d.medtech.sections} />
      </NewsSection>
    </div>
  )
}

function checkText(d: DashboardData): string {
  if (d.checking) return 'Checking for news now. New drafts appear here as they are written.'
  const last = d.last_check_at ? `Last check ${ago(d.last_check_at)}. ` : ''
  return d.auto_news
    ? `${last}News is checked every hour, next at ${clock(d.next_run_at)}.`
    : 'Automatic news is off. News comes in when you press Filters & refresh on a review page.'
}

function NewsSection({ title, stream, news, intro, children }: { title: string; stream: NewsStream; news: DashboardNews; intro?: ReactNode; children: ReactNode }) {
  const page = STREAM[stream]
  return (
    <section aria-label={title}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="display text-2xl font-semibold">{title}</h2>
          {intro && <p className="mt-1 text-sm text-muted">{intro}</p>}
        </div>
        <Tip tip={{ title: page.review, description: 'Read, edit and approve the drafts.' }}>
          <Link to={`${page.path}?status=draft&days=all`} className="inline-flex h-9 items-center gap-2 rounded-lg border border-line bg-panel px-4 text-sm font-medium hover:border-faint">
            Review drafts <ArrowRight className="size-4" />
          </Link>
        </Tip>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line-soft bg-line-soft sm:grid-cols-4">
        <Count label="In review" n={news.draft} to={`${page.path}?status=draft&days=all`} strong />
        <Count label="Written in the last 24 hours" n={news.today} />
        <Count label="Approved" n={news.approved} to={`${page.path}?status=approved&days=all`} />
        <Count label="Published" n={news.published} to={`${page.path}?status=published&days=all`} />
      </dl>

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2">{children}</div>
        <Latest news={news} stream={stream} />
      </div>
    </section>
  )
}

function Count({ label, n, to, strong }: { label: string; n: number; to?: string; strong?: boolean }) {
  const body = (
    <>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className={clsx('display mt-1 text-3xl font-bold tabular-nums', strong && n > 0 && 'text-accent')}>{n}</dd>
    </>
  )
  return to ? (
    <Link to={to} className="flex flex-col justify-between bg-panel p-4 hover:bg-panel-2">{body}</Link>
  ) : (
    <div className="flex flex-col justify-between bg-panel p-4">{body}</div>
  )
}

function Latest({ news, stream }: { news: DashboardNews; stream: NewsStream }) {
  return (
    <Card className="min-w-0 self-start p-5">
      <h3 className="text-sm font-semibold">Newest drafts</h3>
      {news.latest.length === 0 ? (
        <p className="mt-3 text-sm text-muted">
          No drafts are waiting. To get news, open{' '}
          <Link to={STREAM[stream].path} className="text-accent hover:underline">{STREAM[stream].review}</Link> and press Filters & refresh.
        </p>
      ) : (
        <ul className="mt-2 divide-y divide-line-soft">
          {news.latest.map((a) => (
            <li key={a.id}>
              <Link to={`/review/${a.id}`} className="group flex items-center gap-3 py-3">
                <span className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-lg bg-panel-2 text-faint">
                  {a.image_url ? <SafeImg src={a.image_url} alt="" className="size-full object-cover" loading="lazy" /> : <Newspaper className="size-4" />}
                </span>
                <span className="min-w-0">
                  <span className="line-clamp-2 text-sm leading-snug group-hover:text-accent">{a.headline}</span>
                  <span className="mt-0.5 block truncate text-xs text-faint">{[a.org_name, ago(a.created_at)].filter(Boolean).join(' · ')}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

/** Opens a review page with only these organizations' drafts (the same choice its own cards make). */
function useOpenDrafts(stream: NewsStream) {
  const orgs = useOrgChoice(stream)
  const navigate = useNavigate()
  return (ids: string[]) => {
    orgs.set(ids)
    navigate(`${STREAM[stream].path}?status=draft&days=all`)
  }
}

function OrgDraftCards({ stream }: { stream: NewsStream }) {
  const open = useOpenDrafts(stream)
  return <OrgCards stream={stream} chosen={[]} all={false} dense onPick={(id) => open(id ? [id] : [])} />
}

function MedtechSections({ sections }: { sections: MedtechSection[] }) {
  const open = useOpenDrafts('medtech')
  if (!sections.length)
    return (
      <p className="rounded-xl border border-line-soft bg-panel px-4 py-6 text-sm text-muted">
        The list is empty. <Link to="/maryland-medtech" className="text-accent hover:underline">Get the people and organizations</Link> first.
      </p>
    )
  return (
    <ul className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
      {sections.map((s) => (
        <li key={s.key} className="flex flex-col justify-between gap-3 rounded-xl border border-line-soft bg-panel p-4">
          <div>
            <h3 className="text-sm font-semibold leading-snug">{s.title}</h3>
            <p className="mt-1 text-xs text-muted">{plural(s.people, 'person', 'people')} · {plural(s.orgs, 'organization')}</p>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <Link to={`/maryland-medtech?section=${encodeURIComponent(s.key)}`} className="text-accent hover:underline">See people</Link>
            {s.drafts > 0 ? (
              <button type="button" onClick={() => open(s.draft_org_ids)} className="text-accent hover:underline">Review {plural(s.drafts, 'draft')}</button>
            ) : (
              <span className="text-faint">No drafts</span>
            )}
          </div>
        </li>
      ))}
    </ul>
  )
}

function KeysBanner() {
  return (
    <div className="flex items-start gap-3 rounded-xl border border-accent/30 bg-accent/[0.06] p-4 text-sm">
      <KeyRound className="mt-0.5 size-4 shrink-0 text-accent" />
      <div>
        <p className="font-medium text-ink">No AI is ready to write drafts</p>
        <p className="mt-0.5 text-muted">Add an AI key on the server. <Link to="/settings" className="text-accent hover:underline">Settings</Link> shows which ones are connected.</p>
      </div>
    </div>
  )
}

function DashboardSkeleton({ error, onRetry }: { error?: string; onRetry: () => void }) {
  if (error)
    return (
      <div className="space-y-3" role="alert">
        <p className="text-sm text-danger">The dashboard didn't load: {error}</p>
        <Button size="sm" onClick={onRetry} tip={{ title: 'Try again', description: 'Load the dashboard again.' }}>Try again</Button>
      </div>
    )
  return (
    <div className="space-y-6" aria-hidden>
      <Skeleton className="h-20 w-1/2" />
      <Skeleton className="h-24" />
      <div className="grid gap-6 xl:grid-cols-3"><Skeleton className="h-72 xl:col-span-2" /><Skeleton className="h-72" /></div>
    </div>
  )
}
