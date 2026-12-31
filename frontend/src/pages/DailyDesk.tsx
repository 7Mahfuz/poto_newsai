import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  CalendarDays, Camera, ChevronDown, Clock, ExternalLink, EyeOff, FilePenLine, HandCoins, LoaderCircle, MapPin, Newspaper, RefreshCw,
  RotateCcw, Sparkles, Sunrise,
} from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { OrgPicker } from '../components/OrgPicker'
import { RefreshNewsButton, RefreshStatus } from '../components/RefreshNews'
import { SourceListButton } from '../components/SourceListButton'
import { Tip } from '../components/Tooltip'
import { Button, Card, Chip, Empty, Eyebrow, Input, PageHeader, SafeImg, Skeleton, StatusPill } from '../components/ui'
import { api } from '../lib/api'
import { ago, host, plural } from '../lib/format'
import { STREAM } from '../lib/streams'
import type { DeskDay, DeskItem, DeskSection, NewsStream, Region } from '../lib/types'
import { SocialMark, SourceBadges, WebsiteMark } from '../components/SocialBadge'
import { StoryTypeBadge } from '../components/StoryType'
import { PLATFORM_LABEL } from '../lib/social'

const SECTIONS: { key: DeskSection; label: string; icon: typeof Newspaper; help: string }[] = [
  { key: 'news', label: 'News', icon: Newspaper, help: 'Announcements, hires, partnerships and other news from the organizations on the list.' },
  { key: 'events', label: 'Events', icon: CalendarDays, help: 'Upcoming events, workshops, webinars and pitch competitions.' },
  { key: 'funding', label: 'Funding', icon: HandCoins, help: 'Investment rounds, grants, loans, prizes and funding programs.' },
]

/** Hidden from the counts: nobody needs to act on them. */
const QUIET = new Set(['dismissed', 'duplicate'])

const parseDay = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(y, m - 1, day)
}

function dayLabel(d: string, today: string) {
  if (d === today) return 'Today'
  const diff = Math.round((parseDay(today).getTime() - parseDay(d).getTime()) / 86_400_000)
  if (diff === 1) return 'Yesterday'
  return parseDay(d).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
}

/** "today", "yesterday" or "Mon, Dec 8": the words used in Get news' tip and dialog title. */
const rangeText = (d: string, today: string) => {
  const label = dayLabel(d, today)
  return label === 'Today' || label === 'Yesterday' ? label.toLowerCase() : label
}

const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString(undefined, { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : null

/** The desks: the Potomac24 list, the Maryland MedTech list, and the General News websites (DC, MD, VA, PA). */
const deskMeta = (stream: NewsStream) => ({ title: STREAM[stream].desk, source: STREAM[stream].list, review: STREAM[stream].review, reviewPath: STREAM[stream].path })

export function DailyDesk({ stream = 'p24' }: { stream?: NewsStream }) {
  const qc = useQueryClient()
  const general = stream === 'general'
  const medtech = stream === 'medtech'
  const meta = deskMeta(stream)
  const [day, setDay] = useState<string | undefined>(undefined)
  const [section, setSection] = useState<DeskSection>('news')
  const [region, setRegion] = useState<Region | ''>('')
  const [showDismissed, setShowDismissed] = useState(false)

  const desk = useQuery({
    queryKey: ['desk', stream, day ?? 'today'],
    queryFn: () => api.desk(day, stream),
    // Faster while drafts are being written or the hourly check is running, so they show up without a reload.
    refetchInterval: (q) => {
      const d = q.state.data
      const busy = d?.last_run?.status === 'running' || d?.items.some((i) => i.status === 'queued' || i.status === 'writing')
      return busy ? 15_000 : 60_000
    },
  })
  const refresh = () => qc.invalidateQueries({ queryKey: ['desk'] })

  const runNow = useMutation({
    mutationFn: api.runNow,
    onSuccess: (r) => {
      toast.success(general ? 'Checking for news now' : 'Checking for news now', {
        description: `${r.message} ${general ? 'The Potomac24 list goes first, then the General News websites.' : medtech ? 'The Potomac24 list goes first, then the Maryland MedTech pages, if they were not read in the last few hours.' : ''} New drafts appear here as they are written.`,
      })
      setTimeout(refresh, 4000)
    },
    onError: (e: Error) => toast.error("The check didn't start", { description: e.message }),
  })

  const d = desk.data
  const dayItems = d?.items ?? []
  // General News: the state pills narrow everything below (sections, counts, groups).
  const regionCount = (r: Region | '') => dayItems.filter((i) => (!r || i.region === r) && !QUIET.has(i.status)).length
  const items = region ? dayItems.filter((i) => i.region === region) : dayItems
  const inSection = items.filter((i) => i.section === section)
  const counts = Object.fromEntries(SECTIONS.map((s) => [s.key, items.filter((i) => i.section === s.key && !QUIET.has(i.status)).length])) as Record<DeskSection, number>
  const readyCount = (s: DeskSection) => items.filter((i) => i.section === s && i.status === 'drafted' && i.article?.status === 'draft').length

  const ready = inSection.filter((i) => i.status === 'drafted' && i.article && i.article.status === 'draft')
  const reviewed = inSection.filter((i) => i.status === 'drafted' && i.article && i.article.status !== 'draft')
  const writing = inSection.filter((i) => i.status === 'queued' || i.status === 'writing')
  const notWritten = inSection.filter((i) => ['older', 'skipped', 'failed'].includes(i.status) || (i.status === 'drafted' && !i.article))
  const dismissed = inSection.filter((i) => i.status === 'dismissed')
  const running = d?.last_run?.status === 'running'
  // Automatic news is off (the default), or General News: nothing is read by itself. Editors choose the organizations
  // and press Refresh news / Get news (the same button as on the review page).
  const manual = d?.auto.hourly === false

  return (
    <div>
      <PageHeader
        eyebrow="Newsroom"
        title={meta.title}
        actions={
          <>
          {stream !== 'general' && <SourceListButton stream={stream} />}
          {manual ? (
            <RefreshNewsButton from={d.day} to={d.day} rangeText={rangeText(d.day, d.today)} stream={stream} />
          ) : (
          <Button
            variant="outline"
            icon={<RefreshCw className={clsx('size-4', running && 'animate-spin')} />}
            loading={runNow.isPending}
            disabled={running}
            disabledReason={running ? 'A check is running right now. New drafts appear here as they are written.' : undefined}
            onClick={() => runNow.mutate()}
            tip={{ title: general ? 'Check for news now' : 'Check the list now', description: general ? "Don't wait for the hourly check: read the Potomac24 list and then the General News websites now, and write drafts for what's new." : medtech ? "Don't wait for the hourly check: read the Potomac24 list and then the Maryland MedTech pages now, and write drafts for what's new." : "Don't wait for the hourly check: read the Potomac24 list now and write drafts for what's new." }}
          >
            {running ? 'Checking…' : 'Check now'}
          </Button>
          )}
          </>
        }
      >
        {manual && !general ? (
          <>
            News from the {plural(d.auto.orgs, medtech ? 'person or organization' : 'organization', medtech ? 'people and organizations' : undefined)} on {meta.source} is not fetched automatically. Choose which ones under{' '}
            <b className="text-ink">News from</b> and press Refresh news to read them now and write drafts for this day (up to 30 at a time), or press
            Write draft on any story below. Each draft is filed under potomac24.com categories and gets{' '}
            {d.auto.ai_images === false ? 'the source’s photo' : 'an AI picture next to the source’s photo'}. Drafts go to{' '}
            <Link to={meta.reviewPath} className="font-medium text-accent hover:underline">{meta.review}</Link>.
          </>
        ) : manual ? (
          <>
            News from {plural(d.auto.orgs, 'regional news website')} in DC, Maryland, Virginia and Pennsylvania is not fetched
            automatically. Press Get news to read them now and write drafts for the newest stories (up to 15 at a time), or press
            Write draft on any story below. Drafts go to{' '}
            <Link to={meta.reviewPath} className="font-medium text-accent hover:underline">{meta.review}</Link>.
          </>
        ) : general ? (
          <>
            Every hour, after the Potomac24 list, NewsAI reads {d ? plural(d.auto.orgs, 'regional news website') : 'the regional news websites'} in DC,
            Maryland, Virginia and Pennsylvania. It writes drafts for the newest stories (up to {d?.auto.max_per_run ?? 10} an hour, from the
            last {d?.auto.lookback_hours ?? 12} hours, so Potomac24 drafts always go first). The rest stay here with Write draft. Drafts go to{' '}
            <Link to={meta.reviewPath} className="font-medium text-accent hover:underline">{meta.review}</Link>.
          </>
        ) : medtech ? (
          <>
            Every few hours NewsAI reads the news pages of the organizations on the Maryland MedTech list, after the Potomac24 list, and writes drafts
            for what is news. The rest stays here with Write draft. LinkedIn and Facebook posts are read with Get social posts on{' '}
            <Link to={meta.reviewPath} className="font-medium text-accent hover:underline">{meta.review}</Link>.
          </>
        ) : (
          <>
            Every hour NewsAI reads the {d ? plural(d.auto.orgs, 'organization') : 'organizations'} on the Potomac24 list. For each new story it writes a
            draft, files it under potomac24.com categories and adds {d?.auto.ai_images === false ? 'the source’s photo' : 'an AI picture next to the source’s photo'}.
            Choose a section, open a draft and review it.
          </>
        )}
      </PageHeader>

      {manual ? (
        <>
          <OrgPicker stream={stream} social={false} />
          <RefreshStatus stream={stream} />
        </>
      ) : (
        d && <RunStrip d={d} />
      )}

      {/* General News: state pills */}
      {general && d && (
        <div className="mb-4 flex flex-wrap gap-2" role="group" aria-label="Filter by state">
          {[{ key: '' as const, name: 'All states', outlets: [] as string[] }, ...d.regions].map((r) => {
            const n = regionCount(r.key)
            return (
              <Tip
                key={r.key || 'all'}
                tip={{
                  title: r.name,
                  description: r.key ? `${plural(n, 'story', 'stories')} from ${r.name} news websites this day. Outlets read: ${r.outlets.join(', ') || 'none'}.` : `Stories from all four states (${n}).`,
                }}
              >
                <button
                  onClick={() => setRegion(r.key)}
                  aria-pressed={region === r.key}
                  className={clsx(
                    'flex shrink-0 items-center gap-1.5 rounded-pill border px-3 py-1.5 text-[0.8125rem] transition-colors',
                    region === r.key ? 'border-accent bg-accent text-on-accent' : 'border-line bg-panel text-muted hover:border-faint hover:text-ink',
                    region !== r.key && n === 0 && 'opacity-55',
                  )}
                >
                  <MapPin className="size-3.5" />
                  {r.name}
                  <span className={clsx('font-condensed text-xs', region === r.key ? 'opacity-80' : 'text-faint')}>{n}</span>
                </button>
              </Tip>
            )
          })}
        </div>
      )}

      {/* Day picker */}
      {d && (
        <div className="mb-5 flex flex-wrap items-center gap-2">
          {d.days
            .filter((x) => x.day === d.today || x.total > 0 || x.day === d.day)
            .map((x) => (
              <Tip key={x.day} tip={{ title: dayLabel(x.day, d.today), description: `${plural(x.total, 'item')} found · ${plural(x.drafted, 'draft')} written` }}>
                <button
                  onClick={() => setDay(x.day === d.today ? undefined : x.day)}
                  aria-pressed={x.day === d.day}
                  className={clsx(
                    'flex h-9 items-center gap-2 rounded-lg border px-3 text-sm transition-colors',
                    x.day === d.day ? 'border-accent/50 bg-accent/10 font-medium text-ink' : 'border-line bg-panel text-muted hover:text-ink',
                  )}
                >
                  {dayLabel(x.day, d.today)}
                  <span className="font-condensed text-xs text-faint">{x.drafted}/{x.total}</span>
                </button>
              </Tip>
            ))}
          <label className="flex items-center gap-2 text-sm text-muted">
            <span className="sr-only">Another day</span>
            <Input
              type="date"
              value={d.day}
              max={d.today}
              onChange={(e) => e.target.value && setDay(e.target.value === d.today ? undefined : e.target.value)}
              className="h-9 w-40"
              aria-label="Show another day"
            />
          </label>
        </div>
      )}

      {/* Sections */}
      <div className="mb-6">
        <div role="tablist" aria-label="Section" className="inline-flex max-w-full overflow-x-auto rounded-xl border border-line bg-panel-2/60 p-1">
          {SECTIONS.map((s) => (
            <button
              key={s.key}
              role="tab"
              aria-selected={section === s.key}
              onClick={() => setSection(s.key)}
              className={clsx(
                'flex h-9 shrink-0 items-center gap-2 rounded-lg px-2.5 text-sm whitespace-nowrap transition-colors sm:px-3.5',
                section === s.key ? 'bg-panel font-medium text-ink shadow-sm' : 'text-muted hover:text-ink',
              )}
            >
              <s.icon className="size-4" />
              {s.label}
              <span className={clsx('rounded-md px-1.5 font-condensed text-xs', readyCount(s.key) > 0 ? 'bg-accent/15 text-accent' : 'bg-panel-2 text-faint')}>
                {counts[s.key]}
              </span>
            </button>
          ))}
        </div>
        <p className="mt-2 text-xs text-faint">
          {general ? SECTIONS.find((s) => s.key === section)!.help.replace('from the organizations on the list', 'from regional news websites') : SECTIONS.find((s) => s.key === section)!.help}
        </p>
      </div>

      {desk.isPending ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-80" />)}
        </div>
      ) : desk.isError ? (
        <Empty icon={<Sunrise className="size-6" />} title="The desk didn't load" action={<Button onClick={() => desk.refetch()}>Try again</Button>}>
          {desk.error.message}
        </Empty>
      ) : inSection.length === 0 ? (
        <Empty icon={<Sunrise className="size-6" />} title={`No ${SECTIONS.find((s) => s.key === section)!.label.toLowerCase()} ${d!.day === d!.today ? 'yet today' : 'that day'}`}>
          {manual
            ? general
              ? 'General News is not fetched automatically. Press Get news to read the regional news websites for this day.'
              : 'News is not fetched automatically. Choose the organizations under News from and press Refresh news to read them for this day.'
            : d!.day === d!.today
            ? `The list is checked every hour at :${String(d!.auto.cron_minute).padStart(2, '0')}. New stories land here with a draft ready to review.`
            : 'Nothing in this section was found that day. Pick another day or section.'}
        </Empty>
      ) : (
        <div className="space-y-10">
          {ready.length > 0 && (
            <Group title="Ready for review" count={ready.length} help="Written by the AI. Open one to check the text, pick the picture and approve it.">
              <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
                {ready.map((i) => <DraftCard key={i.id} item={i} onChanged={refresh} />)}
              </div>
            </Group>
          )}
          {writing.length > 0 && (
            <Group
              title="Being written"
              count={writing.length}
              help={manual ? 'The AI is writing these now (about a minute each).' : `Up to ${d!.auto.max_per_run} drafts are written at each hourly check; the rest follow at the next one.`}
            >
              <ul className="divide-y divide-line-soft rounded-2xl border border-line-soft bg-panel/80">
                {writing.map((i) => <WaitingRow key={i.id} item={i} cronMinute={d!.auto.cron_minute} />)}
              </ul>
            </Group>
          )}
          {reviewed.length > 0 && (
            <Group title="Reviewed" count={reviewed.length} help="Approved, published or rejected.">
              <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
                {reviewed.map((i) => <DraftCard key={i.id} item={i} onChanged={refresh} />)}
              </div>
            </Group>
          )}
          {notWritten.length > 0 && (
            <NotWritten items={notWritten} lookback={d!.auto.lookback_hours} manual={manual} onChanged={refresh} />
          )}
          {dismissed.length > 0 && (
            <div>
              <button onClick={() => setShowDismissed((v) => !v)} className="flex items-center gap-1.5 text-sm text-muted hover:text-ink">
                <ChevronDown className={clsx('size-4 transition-transform', !showDismissed && '-rotate-90')} />
                {plural(dismissed.length, 'dismissed item')}
              </button>
              {showDismissed && (
                <ul className="mt-3 divide-y divide-line-soft rounded-2xl border border-line-soft bg-panel/80">
                  {dismissed.map((i) => <ItemRow key={i.id} item={i} onChanged={refresh} />)}
                </ul>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

const STEP_TEXT: Record<string, string> = {
  write: 'writing Potomac24 drafts',
  cards: 'writing stories from Funding / Pitch / Events cards',
  medtech_scan: 'reading the Maryland MedTech pages',
  medtech_write: 'writing Maryland MedTech drafts',
  general_scan: 'reading the General News websites',
  general_write: 'writing General News drafts',
}

function RunStrip({ d }: { d: DeskDay }) {
  const r = d.last_run
  const general = d.stream === 'general'
  const minute = `:${String(d.auto.cron_minute).padStart(2, '0')}`
  let text: ReactNode
  if (!r) text = <>No check has run yet. The news is checked every hour at {minute}, or press Check now.</>
  else if (r.status === 'running')
    text = <>Checking now ({STEP_TEXT[r.current_step ?? ''] ?? 'reading the Potomac24 list'})… started {ago(r.started_at)}.</>
  else if (general) {
    const scan = r.stats.general_scan
    const write = r.stats.general_write
    text = (
      <>
        Last check {ago(r.finished_at ?? r.started_at)}
        {scan && <> · {plural(Number(scan.new ?? 0), 'new story', 'new stories')} from {plural(Number(scan.orgs ?? 0), 'website')}</>}
        {write && <> · {plural(Number(write.written ?? 0), 'draft')} written</>}
        {write?.ai_busy === true && <> · the AI was busy, so the rest wait for the next check</>}
        {!!write?.waiting && <> · {String(write.waiting)} waiting</>}
        {!scan && <> · General News wasn't read in that check</>}
        {' '}· next check at {minute}
      </>
    )
  } else if (d.stream === 'medtech') {
    const scan = r.stats.medtech_scan
    const write = r.stats.medtech_write
    text = (
      <>
        Last check {ago(r.finished_at ?? r.started_at)}
        {scan ? <> · {plural(Number(scan.new ?? 0), 'new item')} from {plural(Number(scan.orgs ?? 0), 'organization')}</> : <> · the MedTech pages were read earlier</>}
        {write && <> · {plural(Number(write.written ?? 0), 'draft')} written</>}
        {!!write?.waiting && <> · {String(write.waiting)} waiting</>}
        {' '}· next check at {minute}
      </>
    )
  } else {
    const scan = r.stats.scan
    const write = r.stats.write
    text = (
      <>
        Last check {ago(r.finished_at ?? r.started_at)}
        {scan && <> · {plural(scan.new ?? 0, 'new item')}</>}
        {write && <> · {plural(write.written ?? 0, 'draft')} written</>}
        {!!r.stats.cards?.written && <> · {plural(r.stats.cards.written, 'story', 'stories')} from Funding / Pitch / Events cards</>}
        {!!write?.waiting && <> · {write.waiting} waiting</>}
        {r.status !== 'success' && <> · <Link to="/sources/potomac24" className="font-medium text-accent hover:underline">some feeds had problems</Link></>}
        {' '}· next check at {minute}
      </>
    )
  }
  return (
    <Card className="mb-6 flex items-center gap-3 px-5 py-3 text-sm text-muted">
      {r?.status === 'running' ? <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" /> : <Clock className="size-4 shrink-0 text-faint" />}
      <span role="status">{text}</span>
    </Card>
  )
}

function Group({ title, count, help, children }: { title: string; count: number; help: string; children: ReactNode }) {
  return (
    <section>
      <div className="mb-3">
        <h2 className="display text-xl font-semibold">
          {title} <span className="font-condensed text-sm text-faint">{count}</span>
        </h2>
        <p className="text-xs text-faint">{help}</p>
      </div>
      {children}
    </section>
  )
}

function SectionMove({ item, onChanged }: { item: DeskItem; onChanged: () => void }) {
  const move = useMutation({
    mutationFn: (section: DeskSection) => api.updateDeskItem(item.id, { section }),
    onSuccess: (r) => {
      toast.success(`Moved to ${SECTIONS.find((s) => s.key === r.section)!.label}`, { description: r.title })
      onChanged()
    },
    onError: (e: Error) => toast.error("That didn't move", { description: e.message }),
  })
  return (
    <Tip tip={{ title: 'Change section', description: 'Move this story to News, Events or Funding on the desk.' }}>
      <label className="relative inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-1 font-condensed text-xs uppercase tracking-wide text-muted hover:bg-panel-2 hover:text-ink">
        {SECTIONS.find((s) => s.key === item.section)!.label}
        <ChevronDown className="size-3" />
        <select
          aria-label="Section"
          value={item.section}
          disabled={move.isPending}
          onChange={(e) => move.mutate(e.target.value as DeskSection)}
          className="absolute inset-0 cursor-pointer opacity-0"
        >
          {SECTIONS.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
        </select>
      </label>
    </Tip>
  )
}

function DraftCard({ item, onChanged }: { item: DeskItem; onChanged: () => void }) {
  const a = item.article!
  return (
    <Card className="flex flex-col overflow-hidden">
      <Link to={`/review/${a.id}`} className="relative block aspect-[16/9] bg-panel-2">
        <SafeImg src={a.image_url ?? undefined} alt="" className="size-full object-cover" />
        <SourceBadges websiteUrl={item.website_url} posts={item.social_posts} solid className="absolute right-2 top-2 max-w-[60%]" />
        <StoryTypeBadge type={item.story_type} solid className="absolute bottom-2 left-2" />
        <div className="absolute left-2 top-2 flex gap-1.5">
          {a.has_source_image && (
            <span className="inline-flex items-center gap-1 rounded-md bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-muted">
              <Camera className="size-3" /> Source photo
            </span>
          )}
          {a.has_ai_image && (
            <span className="inline-flex items-center gap-1 rounded-md bg-canvas/85 px-1.5 py-0.5 text-[0.6875rem] text-accent">
              <Sparkles className="size-3" /> AI picture
            </span>
          )}
        </div>
      </Link>
      <div className="flex flex-1 flex-col p-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <Eyebrow className="truncate">{item.org_name}{item.region ? ` · ${item.region}` : ''}</Eyebrow>
          <StatusPill status={a.status} />
        </div>
        <Link to={`/review/${a.id}`} className="display text-lg font-semibold leading-snug hover:text-accent">
          {a.headline}
        </Link>
        {a.dek && <p className="mt-1 line-clamp-2 text-sm text-muted">{a.dek}</p>}
        <div className="mt-3 flex flex-wrap gap-1.5">
          {a.p24_categories.length > 0
            ? a.p24_categories.map((c) => <Chip key={c}>{c}</Chip>)
            : <Chip className="text-faint">No category yet</Chip>}
        </div>
        <div className="mt-auto flex items-center justify-between gap-2 pt-4">
          <SectionMove item={item} onChanged={onChanged} />
          <div className="flex items-center gap-1">
            <Tip tip={{ title: 'Original story', description: `Open the source on ${host(item.url)}.` }}>
              <a href={item.url} target="_blank" rel="noreferrer" aria-label="Open the original story" className="grid size-8 place-items-center rounded-lg text-muted hover:bg-panel-2 hover:text-ink">
                <ExternalLink className="size-4" />
              </a>
            </Tip>
            <Link
              to={`/review/${a.id}`}
              className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 font-condensed text-sm font-semibold text-on-accent hover:bg-accent-hover"
            >
              <FilePenLine className="size-4" /> {a.status === 'draft' ? 'Review' : 'Open'}
            </Link>
          </div>
        </div>
      </div>
    </Card>
  )
}

function WaitingRow({ item, cronMinute }: { item: DeskItem; cronMinute: number }) {
  return (
    <li className="flex items-center gap-3 px-4 py-3">
      {item.status === 'writing' ? <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" /> : <Clock className="size-4 shrink-0 text-faint" />}
      <div className="min-w-0 flex-1">
        <a href={item.url} target="_blank" rel="noreferrer" className="flex min-w-0 items-center gap-1.5 text-sm font-medium hover:text-accent">
          <PostMarks item={item} />
          <StoryTypeBadge type={item.story_type} className="shrink-0" />
          <span className="truncate">{item.title}</span>
        </a>
        <p className="truncate text-xs text-faint">
          {item.org_name} · {item.status === 'writing' ? 'The AI is writing the draft now (about a minute).' : `Written at the next check (:${String(cronMinute).padStart(2, '0')}).`}
          {item.status === 'queued' && item.attempts > 0 && item.error && ` Last try: ${item.error}`}
        </p>
      </div>
    </li>
  )
}

const NOT_WRITTEN_SHOWN = 12

function NotWritten({ items, lookback, manual, onChanged }: { items: DeskItem[]; lookback: number; manual: boolean; onChanged: () => void }) {
  const [all, setAll] = useState(false)
  const shown = all ? items : items.slice(0, NOT_WRITTEN_SHOWN)
  return (
    <Group
      title={manual ? 'Not written yet' : 'Not written automatically'}
      count={items.length}
      help={
        manual
          ? "Stories found but not written yet, and ones the AI couldn't write. Press Write draft for any you want, or Refresh news / Get news to write a day's news."
          : `Older stories (published more than ${lookback} hours before they were found, or with no date), and ones the AI couldn't write. Press Write draft for any you want.`
      }
    >
      <ul className="divide-y divide-line-soft rounded-2xl border border-line-soft bg-panel/80">
        {shown.map((i) => <ItemRow key={i.id} item={i} onChanged={onChanged} />)}
      </ul>
      {items.length > NOT_WRITTEN_SHOWN && (
        <button onClick={() => setAll((v) => !v)} className="mt-2 text-sm font-medium text-accent hover:underline">
          {all ? 'Show fewer' : `Show all ${items.length}`}
        </button>
      )}
    </Group>
  )
}

const REASON: Partial<Record<DeskItem['status'], string>> = {
  older: 'Older or undated',
  skipped: "Couldn't be read",
  failed: 'Writing failed',
  dismissed: 'Dismissed',
  drafted: 'Its draft was deleted',
}

function ItemRow({ item, onChanged }: { item: DeskItem; onChanged: () => void }) {
  const qc = useQueryClient()
  const write = useMutation({
    mutationFn: () => api.writeDeskItem(item.id),
    onSuccess: () => {
      toast.success('Writing a draft', { description: 'It takes about a minute and appears under Ready for review. You can keep working.' })
      qc.invalidateQueries({ queryKey: ['draft-jobs'] })
      onChanged()
    },
    onError: (e: Error) => toast.error("The draft didn't start", { description: e.message }),
  })
  const change = useMutation({
    mutationFn: (action: 'dismiss' | 'restore') => api.updateDeskItem(item.id, { action }),
    onSuccess: (_, action) => {
      toast.success(action === 'dismiss' ? 'Dismissed' : 'Brought back', { description: item.title })
      onChanged()
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const date = item.event_start ? `Event ${when(item.event_start)}` : item.published_at ? `Published ${ago(item.published_at)}` : 'No date'
  return (
    <li className="flex flex-wrap items-center gap-3 px-4 py-3">
      <div className="min-w-0 flex-1">
        <a href={item.url} target="_blank" rel="noreferrer" className="flex min-w-0 items-center gap-1.5 text-sm font-medium hover:text-accent">
          <PostMarks item={item} />
          <StoryTypeBadge type={item.story_type} className="shrink-0" />
          <span className="truncate">{item.title}</span>
        </a>
        <p className="truncate text-xs text-faint">
          {item.org_name} · {date} · <span className={clsx(item.status === 'failed' && 'text-danger')}>{REASON[item.status] ?? item.status}</span>
          {item.error && <> · {item.error}</>}
        </p>
      </div>
      <SectionMove item={item} onChanged={onChanged} />
      {item.status === 'dismissed' ? (
        <Button size="sm" variant="ghost" icon={<RotateCcw className="size-4" />} loading={change.isPending} onClick={() => change.mutate('restore')}
          tip={{ title: 'Bring back', description: 'Put this item back on the desk.' }}>
          Bring back
        </Button>
      ) : (
        <>
          <Button size="sm" variant="ghost" icon={<EyeOff className="size-4" />} loading={change.isPending} onClick={() => change.mutate('dismiss')}
            tip={{ title: 'Dismiss', description: 'Hide this item: nobody will write it. You can bring it back later.' }}>
            <span className="sr-only">Dismiss</span>
          </Button>
          <Button size="sm" variant="outline" icon={<Sparkles className="size-4" />} loading={write.isPending} onClick={() => write.mutate()}
            tip={{ title: 'Write draft', description: 'The AI reads this story, writes a draft, files it under potomac24.com categories and adds a picture.', effect: 'ai' }}>
            Write draft
          </Button>
        </>
      )}
    </li>
  )
}

/** Marks before a desk row's title when it came from (or was joined by) a LinkedIn/Facebook post. A story also
 * found on a website gets the website's globe first, so "both" is visible at a glance. */
function PostMarks({ item }: { item: DeskItem }) {
  const platforms = [...new Set(item.social_posts.map((p) => p.platform))]
  if (!platforms.length) return null
  const names = platforms.map((p) => PLATFORM_LABEL[p]).join(' and ')
  return (
    <span className="flex shrink-0 gap-0.5" title={item.website_url ? `On the website and ${names}` : `From a ${names} post`}>
      {item.website_url && <WebsiteMark />}
      {platforms.map((p) => <SocialMark key={p} platform={p} />)}
    </span>
  )
}
