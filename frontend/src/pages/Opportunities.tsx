import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowUpRight, CalendarClock, CalendarDays, Check, Download, EyeOff, FilePenLine, HandCoins, Link2, MapPin, PencilLine, Plus, RotateCcw, Search, Sparkles,
  Ticket, Trophy,
} from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, Input, PageHeader, SafeImg, Skeleton, StatusPill, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { host, plural } from '../lib/format'
import { KIND_COPY, STATUS_COPY, STATUS_ORDER, deadlineLabel, eventWhen, formatDay, foundVia, opportunitiesCsv, startOfDay } from '../lib/opportunities'
import type { DeadlineTone } from '../lib/opportunities'
import type { DiscoverResult, Opportunity, OpportunityKind, OpportunityStatus } from '../lib/types'
import { OpportunityDialog } from './OpportunityDialog'
import type { DialogState } from './OpportunityDialog'
import { OpportunityStoryDialog } from './OpportunityStoryDialog'

const MAX_STORY_CARDS = 8

/** Only Live cards that are still open can be written up: the story uses checked details only. */
const canWrite = (o: Opportunity) => o.status === 'approved' && !o.is_closed

const KIND_ICON: Record<OpportunityKind, typeof HandCoins> = { funding: HandCoins, pitch: Trophy, event: CalendarDays }

const TONE_STYLE: Record<DeadlineTone, string> = {
  urgent: 'bg-danger text-white',
  soon: 'bg-accent text-on-accent',
  normal: 'bg-panel/90 text-ink',
  closed: 'bg-panel-2/95 text-faint line-through decoration-1',
  none: 'bg-panel/90 text-muted',
}

/** The Funding, Pitch competitions and Events pages: one component, worded for each. */
export function Opportunities({ kind }: { kind: OpportunityKind }) {
  const qc = useQueryClient()
  const copy = KIND_COPY[kind]
  const Icon = KIND_ICON[kind]
  const [today] = useState(() => startOfDay(new Date()))
  const [tab, setTab] = useState<OpportunityStatus | null>(null)
  const [query, setQuery] = useState('')
  const [hideClosed, setHideClosed] = useState(false)
  const [dialog, setDialog] = useState<DialogState | null>(null)
  const [lastSearch, setLastSearch] = useState<DiscoverResult | null>(null)
  const [picked, setPicked] = useState<Set<number>>(() => new Set())
  const [storyIds, setStoryIds] = useState<number[] | null>(null)

  const list = useQuery({ queryKey: ['opportunities', kind], queryFn: () => api.opportunities(kind) })
  const refresh = () => qc.invalidateQueries({ queryKey: ['opportunities'] })
  const counts = list.data?.counts ?? { approved: 0, review: 0, hidden: 0 }
  // Open on "To review" when something is waiting and nothing is live yet.
  const activeTab: OpportunityStatus = tab ?? (counts.approved === 0 && counts.review > 0 ? 'review' : 'approved')

  const find = useMutation({
    mutationFn: () => api.discoverOpportunities(kind),
    onSuccess: (r) => {
      setLastSearch(r)
      const added = r.added.length
      const isEvent = kind === 'event'
      const parts = [
        `Checked ${plural(r.checked, isEvent ? 'new event or link' : 'new link', isEvent ? 'new events and links' : undefined)}.`,
        !!r.from_listings && `${r.from_listings} came from event listings.`,
        r.not_opportunities && (isEvent ? `${r.not_opportunities} weren't a fit for Potomac24 readers.` : `${r.not_opportunities} weren't open ${copy.many}.`),
        r.closed && (isEvent ? `${r.closed} were already over.` : `${r.closed} had already closed.`),
        r.waiting && `${r.waiting} more are waiting: press Find new again.`,
      ].filter(Boolean)
      if (added) toast.success(`Found ${plural(added, copy.one, copy.many)}`, { description: `They're in To review. ${parts.join(' ')}` })
      else toast.info(`No new ${copy.many} this time`, { description: parts.join(' ') || 'Nothing new since the last search.' })
      if (added) setTab('review')
      refresh()
    },
    onError: (e: Error) => toast.error("The search didn't finish", { description: e.message }),
  })

  const setStatus = useMutation({
    mutationFn: ({ o, status }: { o: Opportunity; status: OpportunityStatus }) => api.updateOpportunity(o.id, { status }),
    onSuccess: (o) => {
      const msg = { approved: 'Approved: it is live now', review: 'Moved to To review', hidden: 'Hidden' }[o.status]
      toast.success(msg, { description: o.title })
      refresh()
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })

  const all = list.data?.items ?? []
  const byId = new Map(all.map((o) => [o.id, o]))
  const pickedCards = [...picked].map((id) => byId.get(id)).filter((o): o is Opportunity => !!o && canWrite(o))
  const storyCards = (storyIds ?? []).map((id) => byId.get(id)).filter((o): o is Opportunity => !!o)
  const togglePick = (o: Opportunity) =>
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(o.id)) next.delete(o.id)
      else if (next.size >= MAX_STORY_CARDS) toast.info(`A roundup can cover up to ${MAX_STORY_CARDS} cards`, { description: 'Untick one to add another.' })
      else next.add(o.id)
      return next
    })
  const showTab = (s: OpportunityStatus) => {
    setTab(s)
    setPicked(new Set())
  }
  const q = query.trim().toLowerCase()
  const shown = all.filter(
    (o) =>
      o.status === activeTab &&
      !(hideClosed && o.is_closed) &&
      (!q || [o.title, o.organizer, o.summary, o.amount, o.location, o.region].some((v) => v?.toLowerCase().includes(q))),
  )

  const download = () => {
    const blob = new Blob([opportunitiesCsv(shown)], { type: 'text/csv;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `potomac24-${copy.slug}-${STATUS_COPY[activeTab].tab.toLowerCase().replace(/\s+/g, '-')}.csv`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  const findButton = (
    <Button
      variant="outline"
      icon={<Sparkles className="size-4" />}
      loading={find.isPending}
      onClick={() => find.mutate()}
      tip={{ title: 'Find new', description: copy.findHelp, effect: 'hero' }}
    >
      {find.isPending ? 'Searching…' : 'Find new'}
    </Button>
  )
  const addButton = (
    <Button
      variant="primary"
      icon={<Link2 className="size-4" />}
      onClick={() => setDialog({ mode: 'link' })}
      tip={{ title: 'Add from a link', description: `Paste the page of ${copy.a}. The AI fills in the details for you to check.` }}
    >
      Add from a link
    </Button>
  )

  return (
    <div>
      <PageHeader
        eyebrow="Community"
        title={copy.title}
        actions={
          <>
            {findButton}
            {addButton}
            <Button
              variant="ghost"
              icon={<Plus className="size-4" />}
              onClick={() => setDialog({ mode: 'new' })}
              tip={{ title: 'Add by hand', description: 'Type in the details yourself, for example from an email or a phone call.' }}
            >
              Add by hand
            </Button>
          </>
        }
      >
        {copy.intro}
      </PageHeader>

      {find.isPending && (
        <Card className="mb-6 flex items-center gap-3 px-5 py-4 text-sm text-muted" >
          <Sparkles className="size-4 shrink-0 animate-pulse text-accent" />
          <span role="status">
            {kind === 'event'
              ? 'Reading event listings and searching the news for events. The AI screens the listed events and checks up to 10 new links; this takes 1 to 2 minutes. You can keep working.'
              : `Searching the news for ${copy.many}. The AI checks up to 10 new links each time; this takes about 30 seconds. You can keep working.`}
          </span>
        </Card>
      )}
      {!find.isPending && lastSearch && lastSearch.errors.length > 0 && (
        <Card className="mb-6 px-5 py-3 text-sm text-muted">
          <span className="font-medium text-ink">Some parts of the last search didn't work:</span> {lastSearch.errors.join(' ')}
        </Card>
      )}

      {/* Tabs + filters */}
      <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
        <div>
          <div role="tablist" aria-label="Show" className="inline-flex rounded-xl border border-line bg-panel-2/60 p-1">
            {STATUS_ORDER.map((s) => (
              <button
                key={s}
                role="tab"
                aria-selected={activeTab === s}
                onClick={() => showTab(s)}
                className={clsx(
                  'flex h-9 items-center gap-2 rounded-lg px-3.5 text-sm transition-colors',
                  activeTab === s ? 'bg-panel font-medium text-ink shadow-sm' : 'text-muted hover:text-ink',
                )}
              >
                {STATUS_COPY[s].tab}
                <span
                  className={clsx(
                    'rounded-md px-1.5 font-mono text-[0.6875rem]',
                    s === 'review' && counts.review > 0 ? 'bg-accent/15 text-accent' : 'bg-panel-2 text-faint',
                  )}
                >
                  {counts[s]}
                </span>
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-faint">{STATUS_COPY[activeTab].help}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
            <Input
              type="search"
              aria-label={`Search ${copy.many}`}
              placeholder="Search name, organizer, place…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="w-64 pl-9"
            />
          </div>
          <label className="flex items-center gap-2 text-sm text-muted">
            <Toggle checked={hideClosed} onChange={setHideClosed} label={`Hide ${copy.closedWord}`} />
            Hide {copy.closedWord}
          </label>
          <Button
            variant="ghost"
            size="sm"
            icon={<Download className="size-4" />}
            onClick={download}
            disabled={shown.length === 0}
            disabledReason="Nothing to download in this view."
            tip={{ title: 'Download CSV', description: 'A spreadsheet of the cards shown now (this tab and search). Opens in Excel.' }}
          >
            CSV
          </Button>
        </div>
      </div>

      {list.isPending ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} className="h-96" />
          ))}
        </div>
      ) : list.isError ? (
        <Empty icon={<Icon className="size-6" />} title={`The ${copy.many} didn't load`} action={<Button onClick={() => list.refetch()}>Try again</Button>}>
          {list.error.message}
        </Empty>
      ) : shown.length === 0 ? (
        <EmptyTab
          tab={activeTab}
          kind={kind}
          query={q}
          hiddenClosed={hideClosed && all.some((o) => o.status === activeTab && o.is_closed)}
          waiting={counts.review}
          onShowReview={() => showTab('review')}
          actions={
            <div className="flex flex-wrap justify-center gap-2">
              {findButton}
              {addButton}
            </div>
          }
        />
      ) : (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((o) => (
            <OpportunityCard
              key={o.id}
              o={o}
              today={today}
              busy={setStatus.isPending && setStatus.variables?.o.id === o.id}
              onStatus={(status) => setStatus.mutate({ o, status })}
              onEdit={() => setDialog({ mode: 'edit', item: o })}
              picked={picked.has(o.id)}
              onPick={() => togglePick(o)}
              onWrite={() => setStoryIds([o.id])}
            />
          ))}
        </div>
      )}

      <OpportunityDialog kind={kind} state={dialog} onClose={() => setDialog(null)} onSaved={() => refresh()} />
      {pickedCards.length > 0 && !storyIds && (
        <StoryBar count={pickedCards.length} onClear={() => setPicked(new Set())} onWrite={() => setStoryIds(pickedCards.map((o) => o.id))} />
      )}
      {storyIds && storyCards.length > 0 && (
        <OpportunityStoryDialog
          cards={storyCards}
          today={today}
          onRemove={(o) => {
            setStoryIds((ids) => (ids ?? []).filter((id) => id !== o.id))
            setPicked((prev) => {
              const next = new Set(prev)
              next.delete(o.id)
              return next
            })
          }}
          onClose={() => setStoryIds(null)}
          onStarted={() => {
            setStoryIds(null)
            setPicked(new Set())
          }}
        />
      )}
    </div>
  )
}

function EmptyTab({
  tab,
  kind,
  query,
  hiddenClosed,
  waiting,
  onShowReview,
  actions,
}: {
  tab: OpportunityStatus
  kind: OpportunityKind
  query: string
  hiddenClosed: boolean
  waiting: number
  onShowReview: () => void
  actions: ReactNode
}) {
  const copy = KIND_COPY[kind]
  const Icon = KIND_ICON[kind]
  if (query) return <Empty icon={<Search className="size-6" />} title={`Nothing matches “${query}”`}>Try a shorter word, or look in the other tabs.</Empty>
  if (hiddenClosed)
    return (
      <Empty icon={<CalendarClock className="size-6" />} title={`Only ${copy.closedWord} ones here`}>
        Turn off “Hide {copy.closedWord}” to see them.
      </Empty>
    )
  if (tab === 'approved' && waiting > 0)
    return (
      <Empty icon={<Icon className="size-6" />} title="Nothing live yet" action={<Button variant="primary" onClick={onShowReview}>Review {waiting} waiting</Button>}>
        {plural(waiting, copy.one, copy.many)} {waiting === 1 ? 'is' : 'are'} waiting for you in To review.
      </Empty>
    )
  if (tab === 'approved')
    return (
      <Empty icon={<Icon className="size-6" />} title={`No ${copy.many} yet`} action={actions}>
        Add one from its web page, or press Find new and NewsAI will look for {copy.openWord} {copy.many} in MD, DC, VA and PA.
      </Empty>
    )
  if (tab === 'review')
    return (
      <Empty icon={<Check className="size-6" />} title="Nothing to review" action={actions}>
        You're all caught up. Press Find new to search again.
      </Empty>
    )
  return <Empty icon={<EyeOff className="size-6" />} title="Nothing hidden">Cards you hide end up here.</Empty>
}

/** Bottom bar while cards are ticked for a roundup. */
function StoryBar({ count, onClear, onWrite }: { count: number; onClear: () => void; onWrite: () => void }) {
  // Portalled so it sits at the bottom of the screen, not inside a card.
  return createPortal(
    <div className="fixed inset-x-0 bottom-0 z-30 flex justify-center px-4 pb-4">
      <div className="flex w-full max-w-2xl flex-wrap items-center gap-3 rounded-2xl border border-line bg-panel px-4 py-3 shadow-2xl motion-safe:animate-dialog-in">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{plural(count, 'card')} picked</p>
          <p className="text-xs text-faint">
            {count === 1 ? 'Tick more cards to write one roundup story about all of them.' : `One story covering all of them. Up to ${MAX_STORY_CARDS} cards.`}
          </p>
        </div>
        <Button size="sm" variant="ghost" onClick={onClear} tip={{ title: 'Clear', description: 'Untick all cards.' }}>
          Clear
        </Button>
        <Button
          size="sm"
          variant="primary"
          icon={<Sparkles className="size-3.5" />}
          onClick={onWrite}
          tip={{ title: count === 1 ? 'Write a story' : 'Write a roundup', description: 'Choose a style, then the AI writes a draft for the Potomac24 News Review.', effect: 'ai' }}
        >
          {count === 1 ? 'Write story' : 'Write roundup'}
        </Button>
      </div>
    </div>,
    document.body,
  )
}

function OpportunityCard({
  o,
  today,
  busy,
  onStatus,
  onEdit,
  picked,
  onPick,
  onWrite,
}: {
  o: Opportunity
  today: Date
  busy: boolean
  onStatus: (s: OpportunityStatus) => void
  onEdit: () => void
  picked: boolean
  onPick: () => void
  onWrite: () => void
}) {
  const Icon = KIND_ICON[o.kind]
  const due = deadlineLabel(o, today)
  const copy = KIND_COPY[o.kind]
  return (
    <Card className={clsx('flex flex-col overflow-hidden', o.is_closed && 'opacity-75', picked && 'ring-2 ring-accent')}>
      <div className="relative aspect-[16/9] bg-panel-2">
        {o.image_url ? (
          <SafeImg src={o.image_url} className="size-full object-cover" />
        ) : (
          <div className="grid size-full place-items-center bg-gradient-to-br from-panel-2 to-line-soft text-faint">
            <Icon className="size-10" />
          </div>
        )}
        <span className={clsx('absolute left-3 top-3 rounded-lg px-2.5 py-1 font-mono text-[0.6875rem] font-medium shadow-sm backdrop-blur', TONE_STYLE[due.tone])}>
          {due.text}
        </span>
        {canWrite(o) && (
          <Tip tip={{ title: picked ? 'Picked for a roundup' : 'Pick for a roundup', description: 'Tick several cards to write one story about all of them.' }}>
            <label className="absolute right-3 top-3 flex size-8 cursor-pointer items-center justify-center rounded-lg bg-panel/90 shadow-sm backdrop-blur">
              <input type="checkbox" checked={picked} onChange={onPick} aria-label={`Pick “${o.title}” for a roundup`} className="size-4 accent-[var(--c-accent)]" />
            </label>
          </Tip>
        )}
      </div>

      <div className="flex flex-1 flex-col p-5">
        {o.organizer && <div className="truncate font-mono text-[0.6875rem] uppercase tracking-[0.12em] text-faint">{o.organizer}</div>}
        <button type="button" onClick={onEdit} className="mt-1 text-left">
          <h3 className="display text-xl font-semibold leading-snug hover:text-accent">{o.title}</h3>
        </button>
        {o.kind === 'event' && o.event_date && (
          <div className="mt-2 flex items-center gap-1.5 text-[0.9375rem] font-semibold">
            <CalendarDays className="size-4 shrink-0 text-accent" />
            {eventWhen(o.event_date, o.event_time, today)}
          </div>
        )}
        {o.amount && (
          <div className={clsx('flex items-center gap-1.5 text-[0.9375rem] font-semibold text-success', o.kind === 'event' ? 'mt-1' : 'mt-2')}>
            {o.kind === 'event' ? <Ticket className="size-4 shrink-0" /> : <Icon className="size-4 shrink-0" />}
            {o.amount}
          </div>
        )}
        {o.summary && <p className="mt-2 line-clamp-3 text-sm leading-relaxed text-muted">{o.summary}</p>}

        <div className="mt-3 flex flex-wrap gap-1.5 text-xs text-muted">
          {o.region && (
            <span className="inline-flex items-center gap-1 rounded-md bg-panel-2 px-2 py-0.5">
              <MapPin className="size-3" />
              {o.region}
              {o.location ? ` · ${o.location}` : ''}
            </span>
          )}
          {o.kind !== 'event' && o.deadline && o.event_date && (
            <span className="inline-flex items-center gap-1 rounded-md bg-panel-2 px-2 py-0.5">
              <CalendarClock className="size-3" />
              {copy.eventLabel}: {formatDay(o.event_date, today)}
            </span>
          )}
          {o.kind === 'event' && o.deadline && (
            <span className="inline-flex items-center gap-1 rounded-md bg-panel-2 px-2 py-0.5">
              <CalendarClock className="size-3" />
              {copy.deadlineLabel} {formatDay(o.deadline, today)}
            </span>
          )}
        </div>

        <div className="mt-auto pt-4">
          <div className="flex flex-wrap items-center gap-2">
            {o.status === 'review' ? (
              <>
                <Button size="sm" variant="success" icon={<Check className="size-4" />} loading={busy} onClick={() => onStatus('approved')} tip={{ title: 'Approve', description: 'It is real and still open: make it live.' }}>
                  Approve
                </Button>
                <Button size="sm" variant="ghost" icon={<EyeOff className="size-4" />} disabled={busy} onClick={() => onStatus('hidden')} tip={{ title: 'Hide', description: "Not relevant or not real. A search won't suggest it again." }}>
                  Hide
                </Button>
              </>
            ) : o.status === 'hidden' ? (
              <Button size="sm" variant="outline" icon={<RotateCcw className="size-4" />} loading={busy} onClick={() => onStatus('review')} tip={{ title: 'Bring back', description: 'Move it back to To review.' }}>
                Bring back
              </Button>
            ) : o.apply_url ? (
              <Tip tip={{ title: copy.applyButton, description: `Opens ${host(o.apply_url)} in a new tab.` }}>
                <a
                  href={o.apply_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex h-8 items-center gap-1.5 rounded-lg bg-accent px-3 text-[0.8125rem] font-medium text-on-accent hover:bg-accent-hover"
                >
                  {copy.applyButton} <ArrowUpRight className="size-4" />
                </a>
              </Tip>
            ) : (
              <Button
                size="sm"
                variant="outline"
                icon={<PencilLine className="size-4" />}
                onClick={onEdit}
                tip={{ title: `No ${copy.applyLabel.toLowerCase()} yet`, description: `Edit the card to add it. ${copy.applyHint}` }}
              >
                Add {copy.applyLabel.toLowerCase()}
              </Button>
            )}
            {o.status === 'approved' && (
              <Button
                size="sm"
                variant="outline"
                icon={<FilePenLine className="size-4" />}
                disabled={!canWrite(o)}
                disabledReason={o.kind === 'event' ? "It's over, so a story would send readers to a past event." : 'It has closed, so a story would send readers to a closed program.'}
                onClick={onWrite}
                tip={{ title: 'Write story', description: 'The AI writes a news story from this card and puts it in the Potomac24 News Review.', effect: 'ai' }}
              >
                Write story
              </Button>
            )}
            {o.status === 'approved' && (
              <Button size="sm" variant="ghost" icon={<EyeOff className="size-4" />} disabled={busy} onClick={() => onStatus('hidden')} tip={{ title: 'Hide', description: 'Take it off the live list.' }}>
                Hide
              </Button>
            )}
            <Tip tip={{ title: 'Edit', description: 'Change the details, picture or links, or delete it.' }}>
              <button type="button" aria-label="Edit" onClick={onEdit} className="ml-auto grid size-8 place-items-center rounded-lg text-muted hover:bg-panel-2 hover:text-ink">
                <PencilLine className="size-4" />
              </button>
            </Tip>
          </div>
          {o.stories.length > 0 && (
            <div className="mt-3 flex items-center gap-2 rounded-lg bg-panel-2/70 px-2.5 py-1.5 text-xs">
              <FilePenLine className="size-3.5 shrink-0 text-accent" />
              <Tip tip={{ title: 'Open the story', description: o.stories[0].headline }}>
                <Link to={`/review/${o.stories[0].id}`} className="min-w-0 flex-1 truncate font-medium hover:text-accent">
                  {o.stories[0].headline}
                </Link>
              </Tip>
              <StatusPill status={o.stories[0].status} />
              {o.stories.length > 1 && <span className="shrink-0 text-faint">+{o.stories.length - 1}</span>}
            </div>
          )}
          <div className="mt-3 flex items-center gap-1.5 border-t border-line-soft pt-3 text-xs text-faint">
            <span>{foundVia(o)}</span>
            {o.source_url && (
              <>
                <span>·</span>
                <a href={o.source_url} target="_blank" rel="noreferrer" className="inline-flex min-w-0 items-center gap-1 hover:text-ink">
                  <span className="truncate">{host(o.source_url)}</span>
                  <ArrowUpRight className="size-3 shrink-0" />
                </a>
              </>
            )}
          </div>
        </div>
      </div>
    </Card>
  )
}
