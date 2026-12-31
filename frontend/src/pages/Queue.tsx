import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowDownWideNarrow, ArrowRight, CalendarDays, Check, DownloadCloud, Eye, EyeOff, FileText, LayoutGrid, List, MapPin, Newspaper, Search, SlidersHorizontal, Trash2, X } from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { DraftJobsPanel } from '../components/DraftJobs'
import { OrgStrip, useOrgDrafts } from '../components/OrgCards'
import { OrgPicker } from '../components/OrgPicker'
import { RefreshNewsButton, RefreshStatus } from '../components/RefreshNews'
import { SocialPostsButton, SocialStatusCard } from '../components/SocialPosts'
import { SourceBadges } from '../components/SocialBadge'
import { SourceListButton } from '../components/SourceListButton'
import { ActionLinkButton, KeyDateChip, StoryTypeBadge } from '../components/StoryType'
import { STORY_TYPES, storyTypeMeta } from '../lib/storyTypes'
import { Tip } from '../components/Tooltip'
import { Button, Empty, Input, SafeImg, Skeleton, StatusPill } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { useAutoNews } from '../lib/deskSettings'
import { useOrgChoice } from '../lib/grabOrgs'
import { toast } from 'sonner'
import { CATEGORIES, categoryMeta } from '../lib/categories'
import { ago, easternDate, isDateOnly, plural } from '../lib/format'
import { NEEDS, NEEDS_ORDER } from '../lib/needs'
import { saveReviewQueue } from '../lib/reviewQueue'
import type { ArticleCard, ArticleStatus, DraftNeeds, NewsStream, Region, StoryType } from '../lib/types'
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
    intro: 'AI-written stories on startups, funding, universities, business leaders and the economy in DC, Maryland, Virginia and Pennsylvania. Nothing is published automatically.',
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

/** "checked" is a draft somebody opened, not a status of its own. */
type Tab = ArticleStatus | 'checked' | ''

const TABS: { key: Tab; label: string; desc: string }[] = [
  { key: 'draft', label: 'In review', desc: 'New AI-written drafts nobody has opened yet.' },
  { key: 'checked', label: 'Checked', desc: 'Drafts someone has opened. Still waiting to be approved or rejected.' },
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
  const status = (params.get('status') ?? 'draft') as Tab
  const inDrafts = status === 'draft' || status === 'checked'
  // checked=all: In review with the checked ones too (links that count every draft waiting: dashboard, organizations).
  const withChecked = status === 'draft' && params.get('checked') === 'all'
  const category = params.get('category') ?? ''
  const storyType = (params.get('type') ?? '') as StoryType | ''
  const needs = (inDrafts ? params.get('needs') ?? '' : '') as DraftNeeds | ''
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

  const go = (next: { status?: string; category?: string; type?: string; region?: string; sort?: string; needs?: string; page?: number }) => {
    const p: Record<string, string> = { status: next.status ?? status }
    const c = next.category ?? category
    if (c) p.category = c
    const t = next.type ?? storyType
    if (t) p.type = t
    const r = next.region ?? region
    if (r) p.region = r
    if ((next.sort ?? sort) === 'written') p.sort = 'written'
    const nd = next.needs ?? needs
    if (nd && (p.status === 'draft' || p.status === 'checked')) p.needs = nd
    if (withChecked && next.status === undefined) p.checked = 'all'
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
  // ?get=1: the dashboard's Get news button opens the window straight away.
  const [panel, setPanel] = useState(() => params.get('get') === '1')
  useEffect(() => {
    if (!params.has('get')) return
    setParams((prev) => {
      const p = new URLSearchParams(prev)
      p.delete('get')
      return p
    }, { replace: true })
  }, [params, setParams])
  const [view, setView] = useView()
  const panelName = general ? 'Filters & get news' : 'Filters & refresh'
  const list = useQuery({
    queryKey: ['articles', stream, status, withChecked, category, storyType, region, sort, needs, q, page, allDays || from, allDays || to, hide, orgs.ids],
    queryFn: () =>
      api.articles({
        stream, status: status === 'checked' ? 'draft' : status || undefined, checked: status === 'checked' ? 'yes' : status === 'draft' && !withChecked ? 'no' : undefined, category: category || undefined, story_type: storyType || undefined, region: region || undefined, needs: needs || undefined,
        sort, q, page, size: 24, date_from: allDays ? undefined : from, date_to: allDays ? undefined : to, hide, org: orgs.ids,
      }),
    placeholderData: keepPreviousData,
    // Wait for the organization list, so the page doesn't show every organization first and then jump.
    enabled: loaded && !orgs.loading,
    refetchInterval: auto ? 60_000 : false, // the hourly check's drafts appear without a reload
  })
  // What Previous / Next on the story page go through, and where its back link returns to.
  const { pathname, search: urlSearch } = useLocation()
  useEffect(() => {
    if (list.data && !list.isPlaceholderData) saveReviewQueue({ stream, url: pathname + urlSearch, ids: list.data.items.map((a) => a.id) })
  }, [list.data, list.isPlaceholderData, stream, pathname, urlSearch])
  const waiting = useOrgDrafts(stream, !general).data?.total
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
    setParams({ status: 'draft', checked: 'all', days: 'all', ...(sort === 'written' ? { sort } : {}) })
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
  const needsCounts = loaded ? list.data?.needs_counts ?? {} : {}
  const typeCounts = loaded ? list.data?.type_counts ?? {} : {}
  const regionCounts = loaded ? list.data?.region_counts ?? {} : {}
  const inRegions = Object.values(regionCounts).reduce((a, b) => a + (b ?? 0), 0)
  const titleBits = [storyType ? storyTypeMeta(storyType).plural : '', category].filter(Boolean)
  const inTypes = Object.values(typeCounts).reduce((a, b) => a + (b ?? 0), 0)
  const checkedCount = loaded ? list.data?.checked_count ?? 0 : 0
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
      <header className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <h1 className="display text-3xl font-bold">{page_.name}</h1>
          {(titleBits.length > 0 || region) && <p className="mt-1 text-sm font-medium">{[region && REGIONS.find((r) => r.key === region)?.name, ...titleBits].filter(Boolean).join(' · ')}</p>}
          <p className="mt-1 max-w-2xl text-sm text-muted">{page_.intro} {auto ? page_.auto : page_.manual}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {stream !== 'general' && <SourceListButton stream={stream} />}
          {general && (
            <Tip tip={{ title: 'Regional brief', description: 'One report for editors: top stories, universities, business leaders, upcoming events, open funding and leads for reporters.' }}>
              <Link to="/general/brief" className="inline-flex h-9 items-center gap-2 rounded-lg border border-line px-3.5 font-condensed text-sm font-semibold hover:border-faint">
                <FileText className="size-4" /> Regional brief
              </Link>
            </Tip>
          )}
          <Button
            variant="primary"
            icon={<SlidersHorizontal className="size-4" />}
            tip={{ title: panelName, description: `Dates, ${general ? 'websites, states' : 'organizations'}, types, topics and order, and the button${general ? '' : 's'} to get news now.` }}
            onClick={() => setPanel(true)}
          >
            {panelName}
            {filterCount > 0 && <span className="rounded-pill bg-on-accent/20 px-1.5 font-condensed text-xs" aria-label={`${filterCount} on`}>{filterCount}</span>}
          </Button>
        </div>
      </header>

      <RefreshStatus stream={stream} />
      {!general && <SocialStatusCard stream={stream} />}
      <DraftJobsPanel stream={stream} />

      {!general && <OrgStrip stream={stream} chosen={orgs.ids} all={orgs.all} onPick={pickOrg} />}

      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line-soft bg-panel p-1">
          {TABS.map((t) => {
            const n = !loaded ? '–' : t.key === 'checked' ? checkedCount : t.key === 'draft' ? (counts.draft ?? 0) - (withChecked ? 0 : checkedCount) : t.key ? counts[t.key] ?? 0 : total
            const active = status === t.key
            return (
              <Tip key={t.label} tip={{ title: `${t.label} drafts`, description: loaded ? `${t.desc} (${n} from ${rangeText})` : `${t.desc} Press Fetch news to load ${rangeText}.` }}>
                <button
                  onClick={() => go({ status: t.key })}
                  className={clsx('relative flex items-center gap-2 rounded-lg px-3.5 py-1.5 text-sm whitespace-nowrap transition-colors', active ? 'text-ink' : 'text-muted hover:text-ink')}
                >
                  {active && <motion.span layoutId="queue-tab" className="absolute inset-0 rounded-lg bg-panel-2" transition={{ type: 'spring', duration: 0.35 }} />}
                  <span className="relative">{t.label}</span>
                  <span className={clsx('relative font-condensed text-xs', active ? 'text-accent' : 'text-faint')}>{n}</span>
                </button>
              </Tip>
            )
          })}
        </div>
        <div className="flex w-full items-center gap-2 sm:w-auto">
        <div className="relative min-w-0 flex-1 sm:w-72">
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
        <ViewToggle view={view} onChange={setView} />
        </div>
      </div>

      {inDrafts && loaded && (
        <div className="mb-3 flex gap-2 overflow-x-auto [scrollbar-width:none]" role="group" aria-label="What the drafts still need">
          {NEEDS_ORDER.map((k) => {
            const m = NEEDS[k]
            const n = needsCounts[k] ?? 0
            return (
              <Tip key={k} tip={{ title: m.label, description: `${m.desc} ${needs === k ? 'Press again to show every draft.' : n ? `Show ${n === 1 ? 'this draft' : `these ${n} drafts`}.` : 'None in this view.'}` }}>
                <button
                  type="button"
                  aria-pressed={needs === k}
                  onClick={() => go({ needs: needs === k ? '' : k })}
                  className={clsx('flex h-9 shrink-0 items-center gap-1.5 rounded-lg border px-3 text-[0.8125rem] transition-colors', needs === k ? clsx(m.tone, 'font-medium ring-1 ring-current') : 'border-line-soft bg-panel text-muted hover:border-faint hover:text-ink')}
                >
                  <m.icon className={clsx('size-4', m.iconTone)} /> {m.label} <span className="tabular-nums text-ink">{n}</span>
                </button>
              </Tip>
            )
          })}
        </div>
      )}

      <div className="mb-5 flex flex-wrap items-center gap-2 text-[0.8125rem]" role="group" aria-label="What is shown">
        <span className="text-muted">Showing</span>
        <ActiveFilter label={rangeText.charAt(0).toUpperCase() + rangeText.slice(1)} onOpen={() => setPanel(true)} onRemove={isDefault && !allDays ? undefined : () => setDays(yesterday, today)} />
        {status === 'draft' && loaded && !allDays && orgs.all && waiting !== undefined && waiting > (counts.draft ?? 0) && (
          <Tip tip={{ title: 'Show all days', description: 'Every draft waiting in review, whatever day it was written.' }}>
            <button type="button" onClick={showAllDays} className="rounded-lg px-1.5 py-1 font-medium text-accent hover:underline">{counts.draft ?? 0} of {waiting} waiting · Show all days</button>
          </Tip>
        )}
        {withChecked && checkedCount > 0 && (
          <ActiveFilter label={`Including ${checkedCount} checked`} onOpen={() => go({ status: 'checked' })} onRemove={() => go({ status: 'draft' })} removeLabel="Only drafts nobody has opened" />
        )}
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
                    desc={regionCounts[r.key] ? `Only stories from ${r.name} (${regionCounts[r.key]}).` : `No ${r.name} drafts in this view.`}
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
          title={q ? 'No drafts match that search' : needs ? `No “${NEEDS[needs].label}” drafts here` : !orgs.all && !storyType && !category && !region ? `No drafts from ${orgs.label}${allDays ? '' : ` from ${rangeText}`}` : storyType ? `No ${storyTypeMeta(storyType).plural.toLowerCase()} drafts here` : category ? `No ${category} drafts here` : region ? `No ${REGIONS.find((r) => r.key === region)?.name} drafts here` : status === 'checked' ? 'No checked drafts here' : status === 'draft' ? allDays ? 'No drafts waiting' : `No drafts waiting from ${rangeText}` : allDays ? 'Nothing here' : `Nothing here from ${rangeText}`}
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
                {needs && <Button tip={{ title: 'Show every draft', description: 'Take off this filter.' }} onClick={() => go({ needs: '' })}>Show every draft</Button>}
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
              : status === 'checked' && !storyType && !category && !region
                ? 'When someone opens a draft, it moves here from In review.'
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
          {view === 'list' ? (
            <ul className="divide-y divide-line-soft overflow-hidden rounded-2xl border border-line-soft bg-panel">
              {list.data?.items.map((a) => <DraftRow key={a.id} a={a} showStatus={status === ''} />)}
            </ul>
          ) : (
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
              {list.data?.items.map((a, i) => <DraftCard key={a.id} a={a} i={i} showStatus={status === ''} />)}
            </div>
          )}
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
              <span className="font-condensed text-xs text-faint">page {page} of {pages}</span>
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
              'flex min-w-0 max-w-full items-center rounded-pill border text-[0.8125rem] transition-colors',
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
                {x.on && loaded && <span className="font-condensed text-xs text-faint">{n ?? 0}</span>}
              </button>
            </Tip>
            <Tip tip={{ title: 'Remove from the list', description: `Take ${x.name} off the hidden list: its drafts show again. Add it back from the menu.` }}>
              <button
                type="button"
                onClick={() => onRemove(x.name)}
                aria-label={`Remove ${x.name} from hidden outlets`}
                className="mr-1 grid size-5 place-items-center rounded-pill text-faint hover:bg-panel hover:text-ink"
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
    <span className={clsx('flex min-w-0 max-w-full items-center rounded-pill border', onRemove ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line bg-panel text-muted')}>
      <Tip tip={{ title: 'Change this filter', description: 'Opens the filters.' }}>
        <button type="button" onClick={onOpen} className={clsx('max-w-[18rem] truncate py-1 pl-3 hover:text-ink', onRemove ? 'pr-1' : 'pr-3')}>{label}</button>
      </Tip>
      {onRemove && (
        <Tip tip={{ title: removeLabel, description: label }}>
          <button type="button" onClick={onRemove} aria-label={`${removeLabel}: ${label}`} className="mr-1 grid size-6 place-items-center rounded-pill text-faint hover:bg-panel hover:text-ink">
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
        <span className={clsx('font-condensed text-xs', active ? 'opacity-80' : 'text-faint')}>{count}</span>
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
          'flex shrink-0 items-center gap-1.5 rounded-pill border px-3 py-1.5 text-[0.8125rem] transition-colors',
          active ? 'border-accent bg-accent text-on-accent' : 'border-line bg-panel text-muted hover:border-faint hover:text-ink',
          !active && count === 0 && 'opacity-55',
        )}
      >
        <Icon className="size-3.5" />
        {label}
        <span className={clsx('font-condensed text-xs', active ? 'opacity-80' : 'text-faint')}>{count}</span>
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
          <span className="font-medium text-ink">{a.headline}</span> will be removed for good. The news it came from is kept: to have
          it written again, press {a.stream === 'general' ? 'Get news' : 'Refresh news'} for that day.
        </>
      ),
      confirmLabel: 'Delete draft',
      tone: 'danger',
    })
    if (ok) remove.mutate()
  }
  return (
    <Tip tip={{ title: 'Delete draft', description: 'Remove this draft for good (you are asked first).' }}>
      <button
        type="button"
        onClick={ask}
        disabled={remove.isPending}
        aria-label={`Delete "${a.headline}"`}
        className="grid size-8 shrink-0 place-items-center rounded-lg text-faint hover:bg-danger/10 hover:text-danger disabled:opacity-50"
      >
        <Trash2 className="size-4" />
      </button>
    </Tip>
  )
}

const VIEW_KEY = 'newsai.queue.view'
type View = 'cards' | 'list'

/** Cards or a compact list; remembered in this browser. */
function useView(): [View, (v: View) => void] {
  const [view, setView] = useState<View>(() => (localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'cards'))
  return [
    view,
    (v) => {
      setView(v)
      localStorage.setItem(VIEW_KEY, v)
    },
  ]
}

function ViewToggle({ view, onChange }: { view: View; onChange: (v: View) => void }) {
  const options = [
    { key: 'cards' as const, label: 'Cards', desc: 'Large pictures and summaries.', icon: LayoutGrid },
    { key: 'list' as const, label: 'List', desc: 'One line per draft: more of them on the screen.', icon: List },
  ]
  return (
    <div className="flex shrink-0 gap-1 rounded-lg border border-line-soft bg-panel p-1" role="group" aria-label="View">
      {options.map((o) => (
        <Tip key={o.key} tip={{ title: o.label, description: o.desc }}>
          <button type="button" aria-label={o.label} aria-pressed={view === o.key} onClick={() => onChange(o.key)} className={clsx('grid size-8 place-items-center rounded-md', view === o.key ? 'bg-panel-2 text-ink' : 'text-faint hover:text-ink')}>
            <o.icon className="size-4" />
          </button>
        </Tip>
      ))}
    </div>
  )
}

/** Decide from the list. Approve is offered only when nothing is open; anything else is opened first. */
function QuickActions({ a }: { a: ArticleCard }) {
  const qc = useQueryClient()
  const reload = () => {
    for (const key of ['articles', 'article-counts', 'dashboard', 'stories']) void qc.invalidateQueries({ queryKey: [key] })
    void qc.invalidateQueries({ queryKey: ['article', a.id] })
  }
  const undo = async () => {
    try {
      await api.review(a.id, 'reopen')
      toast.success('Back in review', { description: a.headline })
    } catch (e) {
      toast.error("That wasn't undone", { description: (e as Error).message })
    }
    reload()
  }
  const decide = useMutation({
    mutationFn: (action: 'approve' | 'reject') => api.review(a.id, action),
    onSuccess: (_, action) => {
      toast.success(action === 'approve' ? 'Approved' : 'Rejected', { description: a.headline, duration: 8000, action: { label: 'Undo', onClick: () => void undo() } })
      reload()
    },
    onError: (e: Error) => toast.error("Status didn't change", { description: e.message }),
  })
  if (a.status !== 'draft') return <DeleteDraft a={a} />
  return (
    <div className="flex items-center gap-1">
      <DeleteDraft a={a} />
      <Button size="sm" variant="ghost" disabled={decide.isPending} tip={{ title: 'Reject draft', description: 'Moves it to Rejected. You can undo it.' }} onClick={() => decide.mutate('reject')}>
        Reject
      </Button>
      {a.needs === 'ready' ? (
        <Button size="sm" variant="success" loading={decide.isPending} icon={<Check className="size-3.5" />} tip={{ title: 'Approve draft', description: 'The checks passed. Marks it ready to publish; you can undo it.' }} onClick={() => decide.mutate('approve')}>
          Approve
        </Button>
      ) : (
        <Link to={`/review/${a.id}`} aria-label={`Open "${a.headline}"`} className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line bg-panel px-3 font-condensed text-sm font-semibold hover:border-faint hover:bg-panel-2">
          Open <ArrowRight className="size-3.5" />
        </Link>
      )}
    </div>
  )
}

function NeedsLabel({ needs }: { needs: DraftNeeds }) {
  const m = NEEDS[needs] ?? NEEDS.text // a server that does not send it yet
  return (
    <Tip tip={{ title: m.label, description: m.desc }}>
      <span className={clsx('inline-flex shrink-0 items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium', m.tone)}>
        <m.icon className="size-3.5" /> {m.label}
      </span>
    </Tip>
  )
}

/** Who published it and when; hover for the original headline, length and dates. */
function SourceLine({ a }: { a: ArticleCard }) {
  const at = a.source_published_at
  const age = at ? (isDateOnly(at) ? easternDate(at) : ago(at)) : `drafted ${ago(a.created_at)}`
  const headline = a.source_headlines?.[0]
  const details = [
    headline && `Original headline: ${headline.title}${a.source_headlines.length > 1 ? ` (+${a.source_headlines.length - 1} more)` : ''}`,
    `Drafted ${ago(a.created_at)}${a.word_count ? `, ${a.word_count.toLocaleString()} words` : ''}${a.originality_score !== null ? `, ${Math.round(a.originality_score * 100)}% original wording` : ''}.`,
  ].filter(Boolean)
  return (
    <Tip tip={{ title: a.source_names.join(', ') || 'Newsroom', description: details.join('\n\n') }}>
      <span className="block min-w-0 truncate text-xs text-muted">{[a.source_names[0], a.source_names.length > 1 && `+${a.source_names.length - 1}`].filter(Boolean).join(' ')} · {age}</span>
    </Tip>
  )
}

/** Who opened the story, on its card. */
function OpenedBy({ a }: { a: ArticleCard }) {
  if (!a.opened_by.length) return null
  const names = a.opened_by.map((o) => (o.you ? 'you' : o.name))
  const shown = names.length > 3 ? `${names.slice(0, 2).join(', ')} and ${names.length - 2} more` : names.join(', ')
  return (
    <span className="mt-1 flex items-center gap-1 text-xs text-muted">
      <Eye className="size-3.5 shrink-0" /> <span className="truncate">Opened by {shown}</span>
    </span>
  )
}

function DraftRow({ a, showStatus }: { a: ArticleCard; showStatus: boolean }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 hover:bg-panel-2/40">
      <Link to={`/review/${a.id}`} className="group flex min-w-0 flex-1 basis-72 items-center gap-3">
        <span className="grid h-12 w-[5.35rem] shrink-0 place-items-center overflow-hidden bg-panel-2 text-faint">
          {a.image_url ? <SafeImg src={a.image_url} alt="" loading="lazy" className="size-full object-cover" /> : <Newspaper className="size-4" />}
        </span>
        <span className="min-w-0">
          <span className="site-headline line-clamp-2 text-sm leading-snug group-hover:underline">{a.headline}</span>
          <SourceLine a={a} />
          <OpenedBy a={a} />
        </span>
      </Link>
      <div className="flex items-center gap-2 max-sm:w-full max-sm:justify-between">
        {showStatus && (a.status !== 'draft' || a.checked) && <StatusPill status={a.status} checked={a.checked} />}
            {a.status === 'draft' && <NeedsLabel needs={a.needs} />}
        <QuickActions a={a} />
      </div>
    </li>
  )
}

function DraftCard({ a, i, showStatus }: { a: ArticleCard; i: number; showStatus: boolean }) {
  const topic = categoryMeta(a.category)
  return (
    <motion.div
      className="flex min-w-0 flex-col overflow-hidden border border-line-soft bg-panel transition-[border-color,box-shadow] duration-200 hover:border-line hover:shadow-[0_18px_40px_-22px_rgb(0_0_0/0.35)]"
      initial={{ opacity: 0, y: 14 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: Math.min(i, 8) * 0.04, duration: 0.35 }}
    >
      <Link to={`/review/${a.id}`} className="group flex flex-1 flex-col">
        <div className="relative aspect-[16/9] overflow-hidden bg-panel-2">
          {a.image_url ? (
            <SafeImg src={a.image_url} alt="" loading="lazy" className="size-full object-cover transition-transform duration-500 group-hover:scale-[1.03]" />
          ) : (
            <div className="grid size-full place-items-center text-line"><topic.icon className="size-14" strokeWidth={1.25} /></div>
          )}
          <SourceBadges websiteUrl={a.website_url} posts={a.social_posts} solid className="absolute right-3 top-3 max-w-[70%]" />
        </div>
        <div className="flex flex-1 flex-col px-5 pb-4 pt-4">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            {showStatus && (a.status !== 'draft' || a.checked) && <StatusPill status={a.status} checked={a.checked} />}
            {a.status === 'draft' && <NeedsLabel needs={a.needs} />}
            {a.story_type !== 'news' && <StoryTypeBadge type={a.story_type} />}
            <span>{a.category}</span>
            {a.region && <span className="inline-flex items-center gap-1"><MapPin className="size-3" /> {a.region}</span>}
          </div>
          <h3 className="site-headline mt-2 text-[1.1875rem] leading-snug group-hover:underline">{a.headline}</h3>
          {a.summary && <p className="mt-2 line-clamp-2 text-sm text-muted">{a.summary}</p>}
          {(a.key_dates.length > 0 || a.apply_links.length > 0) && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted">
              {a.key_dates.slice(0, 2).map((d, k) => <KeyDateChip key={k} d={d} compact={a.key_dates.length > 1} />)}
              {a.key_dates.length > 2 && <span>+{a.key_dates.length - 2} dates</span>}
              {a.apply_links.slice(0, 1).map((l) => <ActionLinkButton key={l.url} link={l} />)}
            </div>
          )}
          <div className="mt-auto pt-3"><SourceLine a={a} /><OpenedBy a={a} /></div>
        </div>
      </Link>
      <div className="flex items-center justify-end border-t border-line-soft px-3 py-2.5">
        <QuickActions a={a} />
      </div>
    </motion.div>
  )
}
