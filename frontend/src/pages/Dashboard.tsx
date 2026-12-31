/** The dashboard: what needs the editor now in the Potomac24 news and in Maryland MedTech. Nothing else. */
import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowRight, DownloadCloud, KeyRound, Newspaper, Send } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useOrgDrafts } from '../components/OrgCards'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, SafeImg, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { ago, clock, plural } from '../lib/format'
import { useOrgChoice } from '../lib/grabOrgs'
import { NEEDS, NEEDS_ORDER } from '../lib/needs'
import { clearReviewQueue } from '../lib/reviewQueue'
import { STREAM } from '../lib/streams'
import type { Dashboard as DashboardData, DashboardNews, DraftNeeds, MedtechSection, NewsStream } from '../lib/types'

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
  const first = d.p24.latest[0] ?? d.medtech.latest[0]
  return (
    <div className="space-y-10">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <Eyebrow>{today}</Eyebrow>
          <h1 className="display mt-2 text-3xl font-bold sm:text-4xl">Dashboard</h1>
          <p className="mt-2 text-sm text-muted">{checkText(d)}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Tip tip={{ title: 'Get Potomac24 news', description: 'Choose the days and organizations, then read their websites and posts now.' }}>
            <Link to={`${STREAM.p24.path}?get=1`} className={outline}><DownloadCloud className="size-4" /> Get news</Link>
          </Tip>
          {first && (
            <Tip tip={{ title: 'Start reviewing', description: 'Opens the newest draft. After you approve or reject it, the next one opens.' }}>
              <Link to={`/review/${first.id}`} onClick={clearReviewQueue} className="inline-flex h-10 items-center gap-2 rounded-lg bg-accent px-4 font-condensed text-[0.9375rem] font-semibold text-on-accent hover:bg-accent-hover">
                Start reviewing <ArrowRight className="size-4" />
              </Link>
            </Tip>
          )}
        </div>
      </header>

      {!d.ai_ready && <KeysBanner />}

      <NewsSection title="Potomac24 news" stream="p24" news={d.p24}>
        <BusiestOrgs stream="p24" />
      </NewsSection>

      {d.medtech.draft > 0 || d.medtech.approved > 0 ? (
        <NewsSection title="Maryland MedTech" stream="medtech" news={d.medtech} intro={<MedtechIntro d={d} />}>
          <MedtechSections sections={d.medtech.sections} />
        </NewsSection>
      ) : (
        <QuietMedtech d={d} />
      )}
    </div>
  )
}

const outline = 'inline-flex h-10 items-center gap-2 rounded-lg border border-line bg-panel px-4 font-condensed text-[0.9375rem] font-semibold hover:border-faint hover:bg-panel-2'

function MedtechIntro({ d }: { d: DashboardData }) {
  return (
    <>
      {plural(d.medtech.people, 'Medtech Leader')}, {plural(d.medtech.orgs, 'organization')} and {plural(d.medtech.links, 'page')} on the list
      {d.medtech.to_check > 0 && <>, {d.medtech.to_check} more to check</>}.{' '}
      <Link to="/maryland-medtech" className="font-medium text-accent hover:underline">Open the list</Link>
    </>
  )
}

/** Nothing to do in MedTech: one short card instead of a page of zeros. */
function QuietMedtech({ d }: { d: DashboardData }) {
  return (
    <section aria-label="Maryland MedTech" className="rounded-2xl border border-line-soft bg-panel p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="display text-xl font-semibold">Maryland MedTech</h2>
          <p className="mt-1 text-sm text-muted">No drafts are waiting{d.medtech.published > 0 && `, ${d.medtech.published} published`}. <MedtechIntro d={d} /></p>
        </div>
        <Tip tip={{ title: 'Get MedTech news', description: 'Choose the days and organizations, then read their websites and posts now.' }}>
          <Link to={`${STREAM.medtech.path}?get=1`} className={outline}><DownloadCloud className="size-4" /> Get MedTech news</Link>
        </Tip>
      </div>
      {d.medtech.sections.length > 0 && (
        <ul className="mt-4 flex flex-wrap gap-2">
          {d.medtech.sections.map((s) => (
            <li key={s.key}>
              <Link to={`/maryland-medtech?section=${encodeURIComponent(s.key)}`} className="inline-flex min-h-8 items-center gap-2 rounded-lg bg-panel-2 px-3 py-1 text-[0.8125rem] text-muted hover:text-ink">
                {s.title} <span className="tabular-nums">{s.people}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function checkText(d: DashboardData): string {
  if (d.checking) return 'Checking for news now. New drafts appear here as they are written.'
  const last = d.last_check_at ? `Last check ${ago(d.last_check_at)}. ` : ''
  return d.auto_news
    ? `${last}News is checked every hour, next at ${clock(d.next_run_at)}.`
    : 'Automatic news is off. Press Get news when you want it.'
}

function NewsSection({ title, stream, news, intro, children }: { title: string; stream: NewsStream; news: DashboardNews; intro?: ReactNode; children: ReactNode }) {
  const page = STREAM[stream]
  const all = `${page.path}?status=draft&checked=all&days=all`
  return (
    <section aria-label={title}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="display text-2xl font-semibold">{title}</h2>
          <p className="mt-1 text-sm text-muted">
            {plural(news.draft, 'draft')} waiting, {news.today} written in the last 24 hours, {news.published} published. {intro}
          </p>
        </div>
        <ReviewLink stream={stream} to={all} className="text-sm font-medium text-accent hover:underline">See all drafts</ReviewLink>
      </div>

      <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
        {NEEDS_ORDER.map((k) => {
          const m = NEEDS[k]
          return <Todo key={k} stream={stream} to={`${all}&needs=${k}`} n={news.needs?.[k] ?? 0} label={TODO[k].label} note={TODO[k].note} icon={m.icon} tone={m.tone} />
        })}
        <Todo stream={stream} to={`${page.path}?status=approved&days=all`} n={news.approved} label="Approved, not published" note="Put them on the site, then mark them as published." icon={Send} tone="border-line bg-panel-2 text-ink" />
      </div>

      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="min-w-0 xl:col-span-2"><Latest news={news} stream={stream} /></div>
        <div className="min-w-0">{children}</div>
      </div>
    </section>
  )
}

const TODO: Record<DraftNeeds, { label: string; note: string }> = {
  ready: { label: 'Ready to approve', note: 'Every check passed. Read and approve.' },
  photo: { label: 'Confirm photo rights', note: 'The text is fine. Confirm the photo or pick another.' },
  text: { label: 'Check the text', note: "The checks found something, or haven't run." },
}

/** A link to a review page that shows every organization (a choice left on from last time would hide drafts). */
function ReviewLink({ stream, to, className, children }: { stream: NewsStream; to: string; className?: string; children: ReactNode }) {
  const orgs = useOrgChoice(stream)
  return <Link to={to} onClick={() => orgs.set([])} className={className}>{children}</Link>
}

function Todo({ stream, to, n, label, note, icon: Icon, tone }: { stream: NewsStream; to: string; n: number; label: string; note: string; icon: typeof Send; tone: string }) {
  return (
    <ReviewLink stream={stream} to={to} className={clsx('group flex flex-col rounded-2xl border border-line-soft bg-panel p-4 transition-colors hover:border-faint', n === 0 && 'opacity-60')}>
      <span className="flex items-center justify-between">
        <span className="display text-3xl font-bold tabular-nums">{n}</span>
        <span className={clsx('grid size-9 place-items-center rounded-lg border', tone)}><Icon className="size-4" /></span>
      </span>
      <span className="mt-2 text-sm font-medium group-hover:text-accent">{label}</span>
      <span className="mt-0.5 text-xs leading-relaxed text-muted max-sm:hidden">{note}</span>
    </ReviewLink>
  )
}

function Latest({ news, stream }: { news: DashboardNews; stream: NewsStream }) {
  return (
    <Card className="min-w-0 self-start p-5">
      <h3 className="block-heading">Newest drafts</h3>
      {news.latest.length === 0 ? (
        <p className="mt-3 text-sm text-muted">
          No drafts are waiting. To get news, open{' '}
          <Link to={STREAM[stream].path} className="font-medium text-accent hover:underline">{STREAM[stream].review}</Link> and press Filters & refresh.
        </p>
      ) : (
        <ul className="mt-2 grid grid-cols-1 gap-x-6 md:grid-cols-2">
          {news.latest.map((a) => (
            <li key={a.id} className="min-w-0 border-t border-line-soft">
              <Link to={`/review/${a.id}`} onClick={clearReviewQueue} className="group flex items-center gap-3 py-3">
                <span className="grid h-12 w-[5.35rem] shrink-0 place-items-center overflow-hidden bg-panel-2 text-faint">
                  {a.image_url ? <SafeImg src={a.image_url} alt="" className="size-full object-cover" loading="lazy" /> : <Newspaper className="size-4" />}
                </span>
                <span className="min-w-0">
                  <span className="site-headline line-clamp-2 text-sm leading-snug group-hover:text-accent">{a.headline}</span>
                  <span className="mt-0.5 block truncate text-xs text-muted">{[a.org_name, ago(a.created_at)].filter(Boolean).join(' · ')}</span>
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
    navigate(`${STREAM[stream].path}?status=draft&checked=all&days=all`)
  }
}

/** Where most of the waiting drafts come from. */
function BusiestOrgs({ stream }: { stream: NewsStream }) {
  const open = useOpenDrafts(stream)
  const q = useOrgDrafts(stream)
  if (q.isPending) return <Skeleton className="h-72" />
  const orgs = [...(q.data?.orgs ?? [])].filter((o) => o.drafts > 0).sort((a, b) => b.drafts - a.drafts)
  const max = orgs[0]?.drafts ?? 1
  return (
    <Card className="p-5">
      <h3 className="block-heading">Drafts by organization</h3>
      {!q.data ? (
        <p className="mt-3 text-sm text-muted" role="alert">The organizations didn't load. They are tried again every minute.</p>
      ) : orgs.length === 0 ? (
        <p className="mt-3 text-sm text-muted">No organization has drafts waiting.</p>
      ) : (
        <ul className="mt-2">
          {orgs.slice(0, 5).map((o) => (
            <li key={o.id}>
              <button type="button" onClick={() => open([o.id])} className="group w-full py-2 text-left text-sm">
                <span className="flex items-baseline justify-between gap-3">
                  <span className="min-w-0 truncate group-hover:text-accent">{o.name}</span>
                  <span className="shrink-0 tabular-nums text-muted">{o.drafts}</span>
                </span>
                <span className="mt-1.5 block h-1 overflow-hidden rounded-full bg-panel-2" aria-hidden>
                  <span className="block h-full rounded-full bg-accent/60" style={{ width: `${Math.max(3, (o.drafts / max) * 100)}%` }} />
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {orgs.length > 5 && <button type="button" onClick={() => open([])} className="mt-2 text-sm font-medium text-accent hover:underline">See all drafts from {plural(orgs.length, 'organization')}</button>}
    </Card>
  )
}

function MedtechSections({ sections }: { sections: MedtechSection[] }) {
  const open = useOpenDrafts('medtech')
  if (!sections.length)
    return (
      <p className="rounded-xl border border-line-soft bg-panel px-4 py-6 text-sm text-muted">
        The list is empty. <Link to="/maryland-medtech" className="font-medium text-accent hover:underline">Get the leaders and organizations</Link> first.
      </p>
    )
  return (
    <ul className="grid grid-cols-1 gap-2.5 sm:max-xl:grid-cols-2">
      {sections.map((s) => (
        <li key={s.key} className="flex flex-col justify-between gap-3 rounded-xl border border-line-soft bg-panel p-4">
          <div>
            <h3 className="text-sm font-semibold leading-snug">{s.title}</h3>
            <p className="mt-1 text-xs text-muted">{plural(s.people, 'leader')} · {plural(s.orgs, 'organization')}</p>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
            <Link to={`/maryland-medtech?section=${encodeURIComponent(s.key)}`} className="font-medium text-accent hover:underline">See leaders</Link>
            {s.drafts > 0 ? (
              <button type="button" onClick={() => open(s.draft_org_ids)} className="font-medium text-accent hover:underline">Review {plural(s.drafts, 'draft')}</button>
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
        <p className="mt-0.5 text-muted">Add an AI key on the server. <Link to="/settings" className="font-medium text-accent hover:underline">Settings</Link> shows which ones are connected.</p>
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
