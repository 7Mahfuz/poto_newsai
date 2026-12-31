/**
 * Regional brief: General News in the client's report format. A-C are the stories that fit the brief, D and E the open
 * entries of the Events, Funding and Pitch competitions pages, F reporting ideas. Prepared on a button press.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowLeft, CircleAlert, ExternalLink, FileDown, FileText, LoaderCircle, Sparkles, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Card, Empty, Input, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { ago, easternDate, plural } from '../lib/format'
import type { BriefListing, BriefStep, BriefStory, RegionalBrief as Brief } from '../lib/types'

const MAX_DAYS = 14
const STEP: Record<BriefStep, string> = {
  scan: 'Reading the websites (a minute or two)…',
  check: 'Choosing the stories that fit the brief…',
  read: 'Reading each story in full…',
  write: 'Summarizing the stories and looking for leads…',
}
const STORY_SECTIONS = [
  { key: 'top', title: 'A. Top regional business & startup news' },
  { key: 'university', title: 'B. University startup & innovation news' },
  { key: 'leaders', title: 'C. Business leaders & startup profiles' },
] as const

const easternToday = () =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date())
const daysBefore = (d: string, n: number) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, day - n)).toISOString().slice(0, 10)
}
const dayText = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(y, m - 1, day).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric' })
}

export function RegionalBrief() {
  const qc = useQueryClient()
  const today = easternToday()
  const [from, setFrom] = useState(daysBefore(today, 6))
  const [to, setTo] = useState(today)
  const q = useQuery({
    queryKey: ['regional-brief'],
    queryFn: api.regionalBrief,
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 4000 : false),
  })
  const running = q.data?.status === 'running'
  const was = useRef(false)
  useEffect(() => {
    if (was.current && q.data?.status === 'done') toast.success('The Regional brief is ready')
    was.current = running
  }, [running, q.data?.status])
  const start = useMutation({
    mutationFn: () => api.startRegionalBrief({ date_from: from, date_to: to }),
    onSuccess: (s) => qc.setQueryData(['regional-brief'], s),
    onError: (e: Error) => toast.error("The brief didn't start", { description: e.message }),
  })
  const word = useMutation({
    mutationFn: api.regionalBriefDocx,
    onSuccess: (blob) => {
      const url = URL.createObjectURL(blob)
      Object.assign(document.createElement('a'), { href: url, download: `potomac24-brief-${q.data?.brief?.date_to ?? today}.docx` }).click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success('Word document downloaded')
    },
    onError: (e: Error) => toast.error("The document wasn't created", { description: e.message }),
  })
  const tooLong = daysBefore(to, MAX_DAYS - 1) > from
  const brief = q.data?.brief ?? null
  const presets = [
    { label: 'Yesterday + today', from: daysBefore(today, 1) },
    { label: 'Last 7 days', from: daysBefore(today, 6) },
  ]

  return (
    <div>
      <Link to="/general" className="mb-3 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
        <ArrowLeft className="size-4" /> General News Review
      </Link>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="display text-3xl font-bold">Regional brief</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            Startup, university and business news from Maryland, Virginia, Washington, DC and Pennsylvania, with upcoming events, open funding and ideas for reporters. It writes no drafts.
          </p>
        </div>
        <Button
          variant="outline"
          icon={<FileDown className="size-4" />}
          loading={word.isPending}
          disabled={!brief}
          disabledReason="Prepare a brief first."
          tip={{ title: 'Download as Word', description: 'The brief below as a Word document, to send or print.' }}
          onClick={() => word.mutate()}
        >
          Word
        </Button>
      </header>

      <Card className="mb-5 p-4">
        <div className="flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Days">
          {presets.map((p) => {
            const on = from === p.from && to === today
            return (
              <button
                key={p.label}
                type="button"
                aria-pressed={on}
                onClick={() => {
                  setFrom(p.from)
                  setTo(today)
                }}
                className={clsx('h-9 rounded-lg border px-3 transition-colors', on ? 'border-accent/50 bg-accent/10 font-medium text-ink' : 'border-line bg-panel text-muted hover:text-ink')}
              >
                {p.label}
              </button>
            )
          })}
          <label className="flex items-center gap-1.5 text-muted">
            from
            <Input type="date" value={from} max={today} onChange={(e) => e.target.value && (setFrom(e.target.value), to < e.target.value && setTo(e.target.value))} className="h-9 w-40" aria-label="From day" />
          </label>
          <label className="flex items-center gap-1.5 text-muted">
            to
            <Input type="date" value={to} min={from} max={today} onChange={(e) => e.target.value && setTo(e.target.value)} className="h-9 w-40" aria-label="To day" />
          </label>
          <Button
            variant="primary"
            className="ml-auto"
            icon={<Sparkles className="size-4" />}
            loading={start.isPending || running}
            disabled={running || tooLong}
            disabledReason={running ? 'A brief is being prepared.' : `Pick at most ${MAX_DAYS} days.`}
            tip={{ title: 'Prepare the brief', description: 'Reads the General News websites and summarizes the stories that fit. The last 24 hours come first. Takes a few minutes; you can leave this page.', effect: 'ai' }}
            onClick={() => start.mutate()}
          >
            {running ? 'Preparing…' : brief ? 'Prepare a new brief' : 'Prepare the brief'}
          </Button>
        </div>
        {running && (
          <p role="status" className="mt-3 flex items-center gap-2 text-sm text-muted">
            <LoaderCircle className="size-4 animate-spin text-accent" /> {STEP[q.data?.step ?? 'scan']} {brief && 'The last brief stays below until then.'}
          </p>
        )}
        {q.data?.status === 'failed' && (
          <p role="alert" className="mt-3 flex items-center gap-2 text-sm text-danger">
            <CircleAlert className="size-4 shrink-0" /> The brief wasn't finished: {q.data.error}
          </p>
        )}
      </Card>

      {q.isPending ? (
        <Skeleton className="h-96" />
      ) : q.isError ? (
        <Empty icon={<FileText className="size-6" />} title="The brief didn't load" action={<Button onClick={() => q.refetch()}>Try again</Button>}>
          {q.error.message}
        </Empty>
      ) : brief ? (
        <BriefBody brief={brief} />
      ) : (
        !running && (
          <Empty icon={<FileText className="size-6" />} title="No brief yet">
            Choose the days and press Prepare the brief. Events and funding come from the Events, Funding and Pitch competitions pages.
          </Empty>
        )
      )}
    </div>
  )
}

function BriefBody({ brief }: { brief: Brief }) {
  const s = brief.sections
  const st = brief.stats
  const headline = new Map([...s.top, ...s.university, ...s.leaders].map((x) => [x.id, x.headline]))
  const notes = [
    `${plural(st.fit, 'story', 'stories')} of ${st.found} fit the brief`,
    st.in_earlier_briefs ? `${st.in_earlier_briefs} left out: already in an earlier brief` : null,
    st.more ? `${st.more} more not shown: choose fewer days to see them` : null,
    st.unread_sources ? `${plural(st.unread_sources, 'website')} couldn't be read this time` : null,
    st.not_summarized ? `${plural(st.not_summarized, 'story', 'stories')} not summarized (the AI was busy)` : null,
  ].filter(Boolean)
  return (
    <div className="space-y-10">
      <p className="text-sm text-muted">
        <b className="text-ink">{dayText(brief.date_from)} to {dayText(brief.date_to)}</b> · prepared {ago(brief.created_at)} · {notes.join(' · ')}. Check each story against its source before publishing.
      </p>
      {STORY_SECTIONS.map((sec) => (
        <Section key={sec.key} title={sec.title} empty="No stories for these days.">
          {s[sec.key].map((x) => <Story key={x.id} s={x} />)}
        </Section>
      ))}
      <Section title="D. Upcoming business & university events" empty={<>No upcoming events are listed. Press Find new on the <PageLink to="/events">Events</PageLink> page.</>}>
        {s.events.map((x) => <Listing key={x.id} x={x} />)}
      </Section>
      <Section title="E. Funding & business opportunities" empty={<>Nothing open is listed. Press Find new on the <PageLink to="/funding">Funding</PageLink> or <PageLink to="/pitch-competitions">Pitch competitions</PageLink> page.</>}>
        {s.opportunities.map((x) => <Listing key={x.id} x={x} />)}
      </Section>
      <Section title="F. News leads for journalists" empty="No leads this time.">
        {s.leads.map((l) => (
          <Card key={l.angle} className="p-5">
            <h3 className="font-semibold">{l.angle}</h3>
            {l.why && <p className="mt-1 text-sm text-muted">{l.why}</p>}
            {l.questions.length > 0 && <ul className="mt-3 list-disc space-y-1 pl-5 text-sm">{l.questions.map((x) => <li key={x}>{x}</li>)}</ul>}
            <Facts rows={[['Interviews', l.interviews.join('; ')], ['Based on', l.stories.map((id) => headline.get(id)).filter(Boolean).join('; ')]]} />
          </Card>
        ))}
      </Section>
    </div>
  )
}

const PageLink = ({ to, children }: { to: string; children: ReactNode }) => <Link to={to} className="font-medium text-accent hover:underline">{children}</Link>

function Section({ title, empty, children }: { title: string; empty: ReactNode; children: ReactNode[] }) {
  return (
    <section>
      <h2 className="display mb-3 text-xl font-semibold">
        {title} <span className="font-condensed text-sm font-normal text-faint">{children.length}</span>
      </h2>
      {children.length ? <div className="space-y-3">{children}</div> : <p className="text-sm text-muted">{empty}</p>}
    </section>
  )
}

function Facts({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, v]) => v)
  if (!shown.length) return null
  return (
    <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[9rem_1fr]">
      {shown.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted">{k}</dt>
          <dd className="min-w-0 break-words">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

const Out = ({ href, children }: { href: string; children: ReactNode }) => (
  <a href={href} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
    {children} <ExternalLink className="size-3.5 shrink-0" />
  </a>
)

const Warn = ({ children }: { children: ReactNode }) => (
  <p className="mt-2 flex items-start gap-1.5 text-sm text-amber-800 dark:text-amber-300">
    <TriangleAlert className="mt-0.5 size-4 shrink-0" /> <span>{children}</span>
  </p>
)

function Story({ s }: { s: BriefStory }) {
  return (
    <Card className="p-5">
      <p className="text-xs text-muted">{[`Published ${easternDate(s.published_at)}`, s.location, s.topic].filter(Boolean).join(' · ')}</p>
      <h3 className="site-headline mt-1 text-lg leading-snug">{s.headline}</h3>
      {s.summary && <p className="mt-2 text-sm leading-relaxed">{s.summary}</p>}
      {!s.ai && <Warn>Not summarized by the AI: these are the source's own lines. Don't publish them as they are.</Warn>}
      {s.ai && s.short_source && <Warn>The full page couldn't be read: this is based on the headline and first lines only.</Warn>}
      {s.confirmed === false && <Warn>Not confirmed by the people or organization involved.</Warn>}
      {s.check.length > 0 && <Warn>Check {s.check.length === 1 ? 'this figure' : 'these figures'}, not found in the source: {s.check.join(', ')}</Warn>}
      <Facts
        rows={[
          ['Why it matters', s.why],
          ['People', s.people.map((p) => (p.role ? `${p.name}, ${p.role}` : p.name)).join('; ')],
          ['Source', <Out key="source" href={s.url}>{s.source}</Out>],
          ['Draft', s.article_id && <PageLink to={`/review/${s.article_id}`}>Open the draft</PageLink>],
        ]}
      />
    </Card>
  )
}

function Listing({ x }: { x: BriefListing }) {
  const event = x.kind === 'event'
  const none = <span className="text-faint">Not stated</span>
  return (
    <Card className="p-5">
      <h3 className="font-semibold leading-snug">{x.title}</h3>
      {x.description && <p className="mt-1.5 text-sm leading-relaxed">{x.description}</p>}
      <Facts
        rows={
          event
            ? [
                ['Date and time', [x.date && dayText(x.date), x.time].filter(Boolean).join(', ') || none],
                ['Venue', x.venue || none],
                ['Organizer', x.organizer || none],
                ['Register by', x.deadline ? dayText(x.deadline) : none],
                ['Registration', x.url ? <Out href={x.url}>Event page</Out> : none],
              ]
            : [
                ['Offered by', x.organizer || none],
                ['Amount', x.amount || none],
                ['Who can apply', x.eligibility || none],
                ['Deadline', x.deadline ? dayText(x.deadline) : none],
                ['Apply', x.url ? <Out href={x.url}>Application page</Out> : none],
              ]
        }
      />
      {!x.approved && <p className="mt-2 text-xs text-muted">Not reviewed by an editor yet.</p>}
    </Card>
  )
}
