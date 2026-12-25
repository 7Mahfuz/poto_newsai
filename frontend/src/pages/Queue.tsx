import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowDownWideNarrow, CalendarDays, DownloadCloud, Eye, EyeOff, LayoutGrid, Link2, MapPin, Newspaper, Search, ShieldAlert, ShieldCheck, SlidersHorizontal, Trash2, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { DraftJobsPanel } from '../components/DraftJobs'
import { OrgCards } from '../components/OrgCards'
import { OrgPicker } from '../components/OrgPicker'
import { RefreshNewsButton, RefreshStatus } from '../components/RefreshNews'
import { SocialPostsButton, SocialStatusCard } from '../components/SocialPosts'
import { SourceBadges } from '../components/SocialBadge'
import { SourceListButton } from '../components/SourceListButton'
import { ActionLinkButton, KeyDateChip, StoryTypeBadge } from '../components/StoryType'
import { STORY_TYPES, storyTypeMeta } from '../lib/storyTypes'
import { Tip } from '../components/Tooltip'
import { Button, Empty, Input, OriginalityMeter, PageHeader, SafeImg, Skeleton, StatusPill } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { useAutoNews } from '../lib/deskSettings'
import { streamOf } from '../lib/streams'
import { useOrgChoice } from '../lib/grabOrgs'
import { toast } from 'sonner'
import { CATEGORIES, categoryMeta } from '../lib/categories'
import { ago, easternDate, isDateOnly, plural } from '../lib/format'
import { inkForName } from '../lib/ink'
import type { ArticleCard, ArticleStatus, NewsStream, Region, StoryType } from '../lib/types'
import { Modal } from './workspace/shared'

/** General News states, in the order of the pills. */
const REGIONS: { key: Region; name: string }[] = [
  { key: 'DC', name: 'Washington, DC' },
  { key: 'MD', name: 'Maryland' },
  { key: 'VA', name: 'Virginia' },
  { key: 'PA', name: 'Pennsylvania' },
]

/** The three review pages: same queue, different news. */
const STREAM_PAGE: Record<NewsStream, { name: string; intro: string; auto: string; manual: string }> = {
  p24: {
    name: 'Potomac24 News Review',
    intro: 'AI-written stories from the Potomac24 list wait here until you approve them. Nothing is published automatically.',
    auto: 'NewsAI checks the organizations every hour and writes the new drafts by itself.',
    manual: 'News is not fetched automatically: open Filters & refresh to read it.',
  },
  medtech: {
    name: 'MedTech News Review',
    intro: 'AI-written stories from the websites and LinkedIn and Facebook posts on the Maryland MedTech list. Nothing is published automatically.',
    auto: 'NewsAI reads their news pages every few hours and writes the new drafts by itself; posts are read when you press Get social posts.',
    manual: 'News is not fetched automatically: open Filters & refresh to read it.',
  },
  general: {
    name: 'General News Review',
    intro: 'AI-written stories from regional news websites in DC, Maryland, Virginia and Pennsylvania. Nothing is published automatically.',
    auto: '',
    manual: 'News is not fetched automatically: open Filters & get news when you want it.',
  },
}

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

/** Outlets whose drafts the queue hides. Kept in this browser; Eventbrite is hidden until the editor shows it. */
type HiddenOutlet = { name: string; on: boolean }
const HIDDEN_KEY = 'newsai.queue.hiddenOutlets'
const DEFAULT_HIDDEN: HiddenOutlet[] = [{ name: 'Eventbrite', on: true }]

function useHiddenOutlets() {
  const [list, setList] = useState<HiddenOutlet[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? 'null')
      if (Array.isArray(saved)) return saved.filter((x) => x && typeof x.name === 'string').map((x) => ({ name: x.name, on: !!x.on }))
    } catch {
      /* a broken value falls back to the default */
    }
    return DEFAULT_HIDDEN
  })
  useEffect(() => {
    localStorage.setItem(HIDDEN_KEY, JSON.stringify(list))
  }, [list])
  const has = (name: string) => list.some((x) => x.name.toLowerCase() === name.toLowerCase())
  return {
    list,
    hide: list.filter((x) => x.on).map((x) => x.name),
    toggle: (name: string) => setList((l) => l.map((x) => (x.name === name ? { ...x, on: !x.on } : x))),
    add: (name: string) => !has(name) && setList((l) => [...l, { name, on: true }]),
    remove: (name: string) => setList((l) => l.filter((x) => x.name !== name)),
    showAll: () => setList((l) => l.map((x) => ({ ...x, on: false }))),
  }
}

const TABS: { key: ArticleStatus | ''; label: string; desc: string }[] = [
  { key: 'draft', label: 'In review', desc: 'AI-written drafts waiting for your editorial decision.' },
  { key: 'approved', label: 'Approved', desc: 'Signed-off stories ready for publication.' },
  { key: 'published', label: 'Published', desc: 'Stories already marked as published.' },
  { key: 'rejected', label: 'Rejected', desc: 'Declined drafts kept for reference.' },
  { key: '', label: 'All', desc: 'Every story across all editorial statuses.' },
]

export function Queue({ stream = 'p24' }: { stream?: NewsStream }) {
  const page_ = STREAM_PAGE[stream]
  const general = stream === 'general'
  const [params, setParams] = useSearchParams()
  const region = (general ? (params.get('region') ?? '').toUpperCase() : '') as Region | ''
  // Newest source story first (when the outlet published it); "written" = newest draft first.
  const sort: 'source' | 'written' = params.get('sort') === 'written' ? 'written' : 'source'
  const status = (params.get('status') ?? 'draft') as ArticleStatus | ''
  const category = params.get('category') ?? ''
  const storyType = (params.get('type') ?? '') as StoryType | ''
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
  // Every day: what the organization cards count and open. Getting news still uses from/to (yesterday and today).
  const allDays = params.get('days') === 'all'
  const loaded = allDays || isDefault || onlyToday || params.get('load') === '1'
  const one = (d: string) => (d === today ? 'today' : d === yesterday ? 'yesterday' : dayText(d))
  const grabText = isDefault ? 'yesterday and today' : from === to ? one(from) : `${one(from)} – ${one(to)}`
  const rangeText = allDays ? 'all days' : grabText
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

  const go = (next: { status?: string; category?: string; type?: string; region?: string; sort?: string; page?: number }) => {
    const p: Record<string, string> = { status: next.status ?? status }
    const c = next.category ?? category
    if (c) p.category = c
    const t = next.type ?? storyType
    if (t) p.type = t
    const r = next.region ?? region
    if (r) p.region = r
    if ((next.sort ?? sort) === 'written') p.sort = 'written'
    if (q) p.q = q
    if (allDays) p.days = 'all'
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
        p.delete('days')
        p.delete('page')
        return p
      },
      { replace: !load },
    )
  }

  const hidden = useHiddenOutlets()
  // "News from": only the drafts of the chosen organizations (the same choice Refresh news reads).
  const orgs = useOrgChoice(stream)
  const orgKey = orgs.ids.join(',')
  // An organization chosen on purpose shows all its drafts, also one on the hidden list (Eventbrite).
  const hide = orgs.all ? hidden.hide : []
  const auto = useAutoNews(stream)
  const [panel, setPanel] = useState(false)
  const panelName = general ? 'Filters & get news' : 'Filters & refresh'
  const list = useQuery({
    queryKey: ['articles', stream, status, category, storyType, region, sort, q, page, allDays || from, allDays || to, hide, orgs.ids],
    queryFn: () =>
      api.articles({
        stream, status: status || undefined, category: category || undefined, story_type: storyType || undefined, region: region || undefined,
        sort, q, page, size: 24, date_from: allDays ? undefined : from, date_to: allDays ? undefined : to, hide, org: orgs.ids,
      }),
    placeholderData: keepPreviousData,
    // Wait for the organization list, so the page doesn't show every organization first and then jump.
    enabled: loaded && !orgs.loading,
    refetchInterval: auto ? 60_000 : false, // the hourly check's drafts appear without a reload
  })
  // Another choice under News from changes which drafts are on each page: start again from page 1.
  const firstOrgKey = useRef(orgKey)
  useEffect(() => {
    if (firstOrgKey.current === orgKey) return
    firstOrgKey.current = orgKey
    if (page > 1) go({ page: 1 })
  }, [orgKey])
  // Refresh news / Get social posts for other days: show those days now, so the new drafts appear as they're written.
  const showDays = () => !loaded && setDays(from, to, true)
  const started = () => {
    showDays()
    setPanel(false) // its progress shows on the page
  }
  const showAllDays = () =>
    setParams((prev) => {
      const p = new URLSearchParams(prev)
      for (const k of ['from', 'to', 'load', 'page']) p.delete(k)
      p.set('days', 'all')
      return p
    })
  // A card's number counts every draft in review, so pressing it shows exactly those.
  const pickOrg = (id: string | null) => {
    orgs.set(id ? [id] : [])
    setSearch('')
    setParams({ status: 'draft', days: 'all', ...(sort === 'written' ? { sort } : {}) })
  }
  const filterCount = [!isDefault || allDays, !orgs.all, region, storyType, category, sort === 'written'].filter(Boolean).length
  const filtered = filterCount > 0
  const clearFilters = () => {
    orgs.set([])
    setSearch('')
    setParams({ status })
  }
  const counts = loaded ? list.data?.counts ?? {} : {}
  const catCounts = loaded ? list.data?.category_counts ?? {} : {}
  const typeCounts = loaded ? list.data?.type_counts ?? {} : {}
  const regionCounts = loaded ? list.data?.region_counts ?? {} : {}
  const inRegions = Object.values(regionCounts).reduce((a, b) => a + (b ?? 0), 0)
  const titleBits = [storyType ? storyTypeMeta(storyType).plural : '', category].filter(Boolean)
  const inTypes = Object.values(typeCounts).reduce((a, b) => a + (b ?? 0), 0)
  const total = Object.values(counts).reduce((a, b) => a + (b ?? 0), 0)
  const inStatus = Object.values(catCounts).reduce((a, b) => a + b, 0)
  const pages = list.data ? Math.ceil(list.data.total / list.data.size) : 1
  const hiddenCounts = loaded ? list.data?.hidden_counts ?? {} : {}
  const hiddenTotal = hide.reduce((a, n) => a + (hiddenCounts[n] ?? 0), 0)
  // Showing or hiding an outlet changes which drafts are on each page: start again from page 1.
  const changeHidden = (fn: () => void) => {
    fn()
    if (page > 1) go({ page: 1 })
  }

  return (
    <div>
      <PageHeader
        eyebrow={page_.name}
        title={titleBits.length || region ? `${[region && REGIONS.find((r) => r.key === region)?.name, ...titleBits].filter(Boolean).join(' · ')} drafts` : 'Drafts'}
        actions={
          <>
          {stream !== 'general' && <SourceListButton stream={stream} />}
          <Button
            variant="primary"
            icon={<SlidersHorizontal className="size-4" />}
            tip={{ title: panelName, description: `Dates, ${general ? 'websites, states' : 'organizations'}, types, topics and order, and the button${general ? '' : 's'} to get news now.` }}
            onClick={() => setPanel(true)}
          >
            {panelName}
            {filterCount > 0 && <span className="rounded-full bg-on-accent/20 px-1.5 font-mono text-[0.6875rem]" aria-label={`${filterCount} on`}>{filterCount}</span>}
          </Button>
          </>
        }
      >
        {page_.intro} {auto ? page_.auto : page_.manual}
      </PageHeader>

      <RefreshStatus stream={stream} />
      {!general && <SocialStatusCard stream={stream} />}
      <DraftJobsPanel stream={stream} />

      {!general && <OrgCards stream={stream} chosen={orgs.ids} all={orgs.all} onPick={pickOrg} />}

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

      <div className="mb-5 flex flex-wrap items-center gap-2 text-[0.8125rem]" role="group" aria-label="What is shown">
        <span className="text-muted">Showing</span>
        <ActiveFilter label={rangeText.charAt(0).toUpperCase() + rangeText.slice(1)} onOpen={() => setPanel(true)} onRemove={isDefault && !allDays ? undefined : () => setDays(yesterday, today)} />
        {!orgs.all && <ActiveFilter label={orgs.label} onOpen={() => setPanel(true)} onRemove={() => orgs.set([])} />}
        {region && <ActiveFilter label={REGIONS.find((r) => r.key === region)?.name ?? region} onOpen={() => setPanel(true)} onRemove={() => go({ region: '' })} />}
        {storyType && <ActiveFilter label={storyTypeMeta(storyType).plural} onOpen={() => setPanel(true)} onRemove={() => go({ type: '' })} />}
        {category && <ActiveFilter label={category} onOpen={() => setPanel(true)} onRemove={() => go({ category: '' })} />}
        {sort === 'written' && <ActiveFilter label="Newest written first" onOpen={() => setPanel(true)} onRemove={() => go({ sort: 'source' })} />}
        {hiddenTotal > 0 && <ActiveFilter label={`${hiddenTotal} hidden from ${hide.join(', ')}`} onOpen={() => setPanel(true)} onRemove={() => changeHidden(hidden.showAll)} removeLabel="Show them" />}
      </div>

      <Modal open={panel} onClose={() => setPanel(false)} wide title={general ? 'Filters & get news' : 'Filters & refresh'}>
        <div className="space-y-6 px-5 py-5">
          <Group title="Get news now">
            <p className="mb-3 text-sm text-muted">
              {auto ? 'News is checked every hour by itself. To read it sooner, press a button: it reads ' : 'Reads '}
              <b className="text-ink">{orgs.label}</b> for <b className="text-ink">{grabText}</b>. Change the dates and {general ? 'websites' : 'organizations'} below.
            </p>
            <div className="flex flex-wrap gap-2">
              <RefreshNewsButton from={from} to={to} rangeText={grabText} stream={stream} onStarted={started} />
              {!general && <SocialPostsButton stream={stream} from={from} to={to} onStarted={started} />}
            </div>
          </Group>
          <Group title="Dates">
            <DayRange today={today} yesterday={yesterday} from={from} to={to} all={allDays} onChange={setDays} onAll={showAllDays} />
          </Group>
          <Group title={general ? 'Websites' : 'Organizations'}>
            <OrgPicker stream={stream} social={!general} filters compact />
          </Group>
          {general && (
            <Group title="State">
              <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by state">
                <TopicChip label="All states" icon={MapPin} count={inRegions} active={!region} onClick={() => go({ region: '' })} desc={`Show drafts from all four states (${inRegions}).`} />
                {REGIONS.map((r) => (
                  <TopicChip
                    key={r.key}
                    label={r.name}
                    icon={MapPin}
                    count={regionCounts[r.key] ?? 0}
                    active={region === r.key}
                    onClick={() => go({ region: region === r.key ? '' : r.key })}
                    desc={regionCounts[r.key] ? `Only drafts from ${r.name} news websites (${regionCounts[r.key]}).` : `No ${r.name} drafts in this view.`}
                  />
                ))}
              </div>
            </Group>
          )}
          <Group title="Type">
            <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by type">
              <TypeChip label="All types" count={inTypes} active={!storyType} onClick={() => go({ type: '' })} desc={`Show news, events, funding and pitch competitions together (${inTypes}).`} />
              {STORY_TYPES.map((t) => (
                <TypeChip
                  key={t.key}
                  label={t.plural}
                  icon={t.icon}
                  tone={t.chip}
                  count={typeCounts[t.key] ?? 0}
                  active={storyType === t.key}
                  onClick={() => go({ type: storyType === t.key ? '' : t.key })}
                  desc={t.desc}
                />
              ))}
            </div>
          </Group>
          <Group title="Topic">
            <div className="flex flex-wrap gap-2" role="group" aria-label="Filter by topic">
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
          </Group>
          <Group title="Order">
            <SortToggle sort={sort} onChange={(next) => go({ sort: next })} />
          </Group>
          <Group title="Hidden outlets">
            {!orgs.all && <p className="mb-2 text-xs text-muted">Not used while you're looking at chosen {general ? 'websites' : 'organizations'}: all their drafts show.</p>}
            <HiddenOutlets
              list={hidden.list}
              counts={hiddenCounts}
              outlets={loaded ? list.data?.source_counts ?? {} : {}}
              loaded={loaded}
              onToggle={(n) => changeHidden(() => hidden.toggle(n))}
              onAdd={(n) => changeHidden(() => hidden.add(n))}
              onRemove={(n) => changeHidden(() => hidden.remove(n))}
            />
          </Group>
        </div>
        <div className="sticky bottom-0 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft bg-panel px-5 py-3">
          <Button
            variant="ghost"
            disabled={!filtered}
            disabledReason="No filters are set."
            tip={{ title: 'Clear filters', description: `Back to yesterday's and today's drafts from every ${general ? 'website' : 'organization'}.` }}
            onClick={clearFilters}
          >
            Clear filters
          </Button>
          <Button
            variant="primary"
            tip={{ title: 'Show the drafts', description: loaded ? 'Close this window. Your filters are already on.' : `Load the drafts from ${rangeText} and close this window.` }}
            onClick={() => {
              showDays()
              setPanel(false)
            }}
          >
            {loaded && list.data ? `Show ${plural(list.data.total, 'draft')}` : 'Show drafts'}
          </Button>
        </div>
      </Modal>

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
      ) : list.isLoading || orgs.loading ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-96" />)}
        </div>
      ) : list.data && list.data.items.length === 0 ? (
        <Empty
          icon={<Newspaper className="size-6" />}
          title={q ? 'No drafts match that search' : !orgs.all && !storyType && !category && !region ? `No drafts from ${orgs.label}${allDays ? '' : ` from ${rangeText}`}` : storyType ? `No ${storyTypeMeta(storyType).plural.toLowerCase()} drafts here` : category ? `No ${category} drafts here` : region ? `No ${REGIONS.find((r) => r.key === region)?.name} drafts here` : status === 'draft' ? allDays ? 'No drafts waiting' : `No drafts waiting from ${rangeText}` : allDays ? 'Nothing here' : `Nothing here from ${rangeText}`}
          action={
            hiddenTotal > 0 && !storyType && !category && !q ? (
              <Button tip={{ title: 'Show hidden outlets', description: `Show the ${plural(hiddenTotal, 'draft')} from ${hide.join(', ')}.` }} onClick={() => changeHidden(hidden.showAll)}>
                Show {hiddenTotal} hidden
              </Button>
            ) : (
              <div className="flex flex-wrap justify-center gap-2">
                <Button
                  variant="primary"
                  icon={<SlidersHorizontal className="size-4" />}
                  tip={{ title: panelName, description: general ? 'Change the filters, or get news now.' : 'Change the filters, or refresh the news now.' }}
                  onClick={() => setPanel(true)}
                >
                  {panelName}
                </Button>
                {(filtered || q) && (
                  <Button
                    variant="ghost"
                    tip={{ title: 'Clear filters', description: `Back to yesterday's and today's drafts from every ${general ? 'website' : 'organization'}.` }}
                    onClick={clearFilters}
                  >
                    Clear filters
                  </Button>
                )}
              </div>
            )
          }
        >
          {hiddenTotal > 0 && !storyType && !category && !q
            ? `${hiddenTotal} draft${hiddenTotal === 1 ? ' is' : 's are'} hidden because ${hiddenTotal === 1 ? 'it comes' : 'they come'} from ${hide.join(', ')}.`
            : q
              ? 'Try another tab, search term or dates.'
              : storyType || category || region
                ? `Try another ${general ? 'state, ' : ''}type, topic or status tab.`
                : status !== 'draft'
                  ? 'Try another tab or other dates.'
                  : auto
                    ? `News is checked every hour and new drafts show here by themselves. To read it now, press ${panelName}.`
                    : `Press ${panelName} to ${general ? 'get news' : 'refresh the news'}. New drafts show here once they're written.`}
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

function HiddenOutlets({
  list,
  counts,
  outlets,
  loaded,
  onToggle,
  onAdd,
  onRemove,
}: {
  list: HiddenOutlet[]
  counts: Record<string, number>
  outlets: Record<string, number>
  loaded: boolean
  onToggle: (name: string) => void
  onAdd: (name: string) => void
  onRemove: (name: string) => void
}) {
  // Outlets in these days that no pill already covers (a pill hides every outlet whose name contains it).
  const covered = (n: string) => list.some((x) => n.toLowerCase().includes(x.name.toLowerCase()))
  const options = Object.entries(outlets).filter(([n]) => !covered(n)).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Hidden outlets">
      {list.map((x) => {
        const n = counts[x.name]
        return (
          <span
            key={x.name}
            className={clsx(
              'flex min-w-0 max-w-full items-center rounded-full border text-[0.8125rem] transition-colors',
              x.on ? 'border-line bg-panel-2 text-muted' : 'border-accent/50 bg-accent/10 text-ink',
            )}
          >
            <Tip
              tip={{
                title: x.on ? `${x.name} is hidden` : `${x.name} is shown`,
                description: x.on
                  ? `Drafts whose source is ${x.name} are left out of the queue${loaded && n ? ` (${n} in these days)` : ''}. Click to show them.`
                  : `Drafts from ${x.name} are in the queue. Click to hide them again.`,
              }}
            >
              <button type="button" onClick={() => onToggle(x.name)} aria-pressed={x.on} className="flex items-center gap-1.5 py-1.5 pl-3 pr-1.5">
                {x.on ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                <span className={clsx('max-w-[11rem] truncate sm:max-w-[16rem]', x.on && 'line-through decoration-faint')}>{x.name}</span>
                {x.on && loaded && <span className="font-mono text-[0.6875rem] text-faint">{n ?? 0}</span>}
              </button>
            </Tip>
            <Tip tip={{ title: 'Remove from the list', description: `Take ${x.name} off the hidden list: its drafts show again. Add it back from the menu.` }}>
              <button
                type="button"
                onClick={() => onRemove(x.name)}
                aria-label={`Remove ${x.name} from hidden outlets`}
                className="mr-1 grid size-5 place-items-center rounded-full text-faint hover:bg-panel hover:text-ink"
              >
                <X className="size-3" />
              </button>
            </Tip>
          </span>
        )
      })}
      <Tip
        tip={{
          title: 'Hide an outlet',
          description: !loaded
            ? 'Press Fetch news first: the menu lists the outlets with drafts in these days.'
            : options.length
              ? 'Pick an outlet to leave its drafts out of the queue. It stays hidden on this browser until you show it.'
              : 'Every outlet with drafts in these days is already on the list.',
        }}
      >
        <select
          value=""
          disabled={!loaded || options.length === 0}
          onChange={(e) => e.target.value && onAdd(e.target.value)}
          aria-label="Hide an outlet"
          className="h-8 max-w-full rounded-lg border border-line bg-panel px-2 text-[0.8125rem] text-muted hover:text-ink disabled:opacity-55"
        >
          <option value="">+ Hide an outlet…</option>
          {options.map(([n, c]) => (
            <option key={n} value={n}>
              {n} ({c})
            </option>
          ))}
        </select>
      </Tip>
    </div>
  )
}

function DayRange({ today, yesterday, from, to, all, onChange, onAll }: { today: string; yesterday: string; from: string; to: string; all: boolean; onChange: (from: string, to: string) => void; onAll: () => void }) {
  const presets = [
    { label: 'Yesterday + today', from: yesterday, desc: "Show the drafts written yesterday and today (Eastern time). This is what the queue opens on, and the days Get social posts reads." },
    { label: 'Today', from: today, desc: 'Show only the drafts written today (Eastern time). Get social posts then reads only today.' },
  ]
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" role="group" aria-label="Dates">
      <span className="flex items-center gap-1.5 text-muted"><CalendarDays className="size-4" /> Written</span>
      <DayButton label="All days" desc="Show every draft, whatever day it was written." on={all} onClick={onAll} />
      {presets.map((d) => {
        return <DayButton key={d.label} label={d.label} desc={d.desc} on={!all && from === d.from && to === today} onClick={() => onChange(d.from, today)} />
      })}
      <label className="flex items-center gap-1.5 text-muted">
        from
        <Input type="date" value={from} max={today} onChange={(e) => e.target.value && onChange(e.target.value, to < e.target.value ? e.target.value : to)} className="h-9 w-40" aria-label="From day" />
      </label>
      <label className="flex items-center gap-1.5 text-muted">
        to
        <Input type="date" value={to} min={from} max={today} onChange={(e) => e.target.value && onChange(from, e.target.value)} className="h-9 w-40" aria-label="To day" />
      </label>
      <span className="text-xs text-faint">
        Eastern time · {all ? 'getting news reads yesterday and today' : 'getting news reads these dates too'}
      </span>
    </div>
  )
}

function DayButton({ label, desc, on, onClick }: { label: string; desc: string; on: boolean; onClick: () => void }) {
  return (
    <Tip tip={{ title: label, description: desc }}>
      <button
        type="button"
        onClick={onClick}
        aria-pressed={on}
        className={clsx('h-9 rounded-lg border px-3 transition-colors', on ? 'border-accent/50 bg-accent/10 font-medium text-ink' : 'border-line bg-panel text-muted hover:text-ink')}
      >
        {label}
      </button>
    </Tip>
  )
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-sm font-semibold text-ink">{title}</h3>
      {children}
    </section>
  )
}

/** One filter in use, on the page: press it to change it, × to take it off. */
function ActiveFilter({ label, onOpen, onRemove, removeLabel = 'Remove' }: { label: string; onOpen: () => void; onRemove?: () => void; removeLabel?: string }) {
  return (
    <span className={clsx('flex min-w-0 max-w-full items-center rounded-full border', onRemove ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line bg-panel text-muted')}>
      <Tip tip={{ title: 'Change this filter', description: 'Opens the filters.' }}>
        <button type="button" onClick={onOpen} className={clsx('max-w-[18rem] truncate py-1 pl-3 hover:text-ink', onRemove ? 'pr-1' : 'pr-3')}>{label}</button>
      </Tip>
      {onRemove && (
        <Tip tip={{ title: removeLabel, description: label }}>
          <button type="button" onClick={onRemove} aria-label={`${removeLabel}: ${label}`} className="mr-1 grid size-6 place-items-center rounded-full text-faint hover:bg-panel hover:text-ink">
            <X className="size-3.5" />
          </button>
        </Tip>
      )}
    </span>
  )
}

function TypeChip({ label, icon: Icon, tone, count, active, onClick, desc }: { label: string; icon?: typeof LayoutGrid; tone?: string; count: number; active: boolean; onClick: () => void; desc: string }) {
  return (
    <Tip tip={{ title: label, description: count || !Icon ? desc : `No ${label.toLowerCase()} drafts in this view.` }}>
      <button
        onClick={onClick}
        aria-pressed={active}
        className={clsx(
          'flex shrink-0 items-center gap-1.5 rounded-lg border px-3 py-1.5 text-[0.8125rem] font-medium transition-colors',
          active ? (tone ? clsx(tone, 'ring-1 ring-current') : 'border-accent bg-accent text-on-accent') : 'border-line bg-panel text-muted hover:border-faint hover:text-ink',
          !active && count === 0 && 'opacity-55',
        )}
      >
        {Icon ? <Icon className="size-3.5" /> : <LayoutGrid className="size-3.5" />}
        {label}
        <span className={clsx('font-mono text-[0.6875rem]', active ? 'opacity-80' : 'text-faint')}>{count}</span>
      </button>
    </Tip>
  )
}

function TopicChip({ label, icon: Icon, count, active, onClick, desc }: { label: string; icon: typeof LayoutGrid; count: number; active: boolean; onClick: () => void; desc?: string }) {
  return (
    <Tip
      tip={{
        title: desc ? label : label === 'All topics' ? 'All topics' : `Topic: ${label}`,
        description: desc ?? (label === 'All topics' ? `Show drafts across every topic (${count}).` : count ? `Filter to ${count} ${label} item${count === 1 ? '' : 's'}.` : `No ${label} drafts in this view.`),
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

/** Order of the drafts: newest source story first (default), or newest draft first. */
function SortToggle({ sort, onChange }: { sort: 'source' | 'written'; onChange: (s: 'source' | 'written') => void }) {
  const options = [
    { key: 'source' as const, label: 'Newest source', desc: 'Drafts whose source story was published most recently come first (when the outlet published it).' },
    { key: 'written' as const, label: 'Newest written', desc: 'Drafts NewsAI wrote most recently come first.' },
  ]
  return (
    <div className="flex items-center gap-2 text-[0.8125rem]" role="group" aria-label="Sort drafts">
      <ArrowDownWideNarrow className="size-4 text-faint" aria-hidden />
      <div className="flex gap-1 rounded-lg border border-line-soft bg-panel p-0.5">
        {options.map((o) => (
          <Tip key={o.key} tip={{ title: `Sort: ${o.label}`, description: o.desc }}>
            <button
              type="button"
              aria-pressed={sort === o.key}
              onClick={() => onChange(o.key)}
              className={clsx('rounded-md px-2.5 py-1 transition-colors', sort === o.key ? 'bg-panel-2 font-medium text-ink' : 'text-muted hover:text-ink')}
            >
              {o.label}
            </button>
          </Tip>
        ))}
      </div>
    </div>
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
          {' '}{streamOf(a.stream).desk}, where you can have it written again.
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

/** The source's own headline under ours, in small type; hover shows each source's full headline. */
function OriginalHeadline({ items }: { items: ArticleCard['source_headlines'] }) {
  if (items.length === 0) return null
  const [first] = items
  const more = items.length - 1
  const tip = {
    title: items.length === 1 ? `Original headline · ${first.source}` : `Original headlines · ${items.length} sources`,
    description: items.length === 1 ? first.title : items.map((h) => `${h.source}: ${h.title}`).join('\n\n'),
  }
  return (
    <Tip tip={tip}>
      <p className="mt-1.5 line-clamp-2 text-[0.6875rem] leading-snug text-faint">
        <span className="font-mono uppercase tracking-[0.1em]">Original headline</span>
        {first.source && <span> · {first.source}</span>}: <span className="italic">{first.title}</span>
        {more > 0 && <span className="not-italic text-muted"> (+{more} more)</span>}
      </p>
    </Tip>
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
          <StoryTypeBadge type={a.story_type} solid className="absolute bottom-3 left-3" />
          <SourceBadges websiteUrl={a.website_url} posts={a.social_posts} solid className="absolute right-3 top-3 max-w-[60%]" />
        </div>
        <div className="flex flex-1 flex-col p-5">
          <span className="flex items-center gap-1.5 font-mono text-[0.6875rem] uppercase tracking-[0.14em] text-accent">
            <topic.icon className="size-3.5" /> {a.category}
            {a.region && (
              <span className="ml-1 inline-flex items-center gap-1 rounded border border-line-soft px-1.5 py-px text-muted">
                <MapPin className="size-3" /> {a.region}
              </span>
            )}
          </span>
          <h3 className="display mt-2 text-xl font-semibold leading-tight group-hover:text-accent">{a.headline}</h3>
          <OriginalHeadline items={a.source_headlines ?? []} />
          {a.summary && <p className="mt-2 line-clamp-2 text-sm text-muted">{a.summary}</p>}
          {(a.key_dates.length > 0 || a.apply_links.length > 0) && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted">
              {a.key_dates.slice(0, 2).map((d, k) => <KeyDateChip key={k} d={d} compact={a.key_dates.length > 1} />)}
              {a.key_dates.length > 2 && <span className="text-faint">+{a.key_dates.length - 2} dates</span>}
              {a.apply_links.slice(0, 2).map((l) => <ActionLinkButton key={l.url} link={l} />)}
            </div>
          )}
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
            {a.word_count > 0 && (
              <>
                <span aria-hidden>·</span>
                <Tip tip={{ title: 'Length', description: `${a.word_count.toLocaleString()} words in the story body (about ${Math.max(1, Math.round(a.word_count / 230))} min read). Set a word range under Rewrite with AI on the draft.` }}>
                  <span>{a.word_count.toLocaleString()} words</span>
                </Tip>
              </>
            )}
            {a.link_count > 0 && (
              <>
                <span aria-hidden>·</span>
                <Tip tip={{ title: 'Links', description: `${a.link_count} link${a.link_count === 1 ? '' : 's'}: the source pages and the links found in them. Open the draft to see them all.` }}>
                  <span className="inline-flex items-center gap-0.5"><Link2 className="size-3" /> {a.link_count}</span>
                </Tip>
              </>
            )}
          </p>
        </div>
      </Link>
      <DeleteDraft a={a} />
    </motion.div>
  )
}
