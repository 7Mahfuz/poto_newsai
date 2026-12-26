import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { BookOpenText, CalendarDays, Globe2, HandCoins, HeartPulse, MapPinned, Layers, LayoutDashboard, ListChecks, LoaderCircle, LogOut, Menu, MessagesSquare, Mic, Network, Newspaper, Radar, Radio, Rss, ScrollText, Search, Settings, Stethoscope, Sunrise, Trophy, X } from 'lucide-react'
import { Fragment, Suspense, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { api } from '../lib/api'
import { isWriting, useDraftJobs } from '../lib/draftJobs'
import type { NewsStream } from '../lib/types'
import { useRecorder } from '../lib/recorder'
import { BrandLogo } from './BrandLogo'
import { CommandPalette } from './CommandPalette'
import { DraftJobsWatcher, WritingPill } from './DraftJobs'
import { ErrorBoundary } from './ErrorBoundary'
import { Skeleton } from './ui'
import { ThemeToggle } from './ThemeToggle'
import { Tip } from './Tooltip'

const NAV: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true, desc: 'Potomac24 news and Maryland MedTech at a glance.' },
  { to: '/queue', label: 'Potomac24 News Review', icon: Newspaper, badge: 'draft' as const, desc: 'AI-written drafts from the Potomac24 list waiting for your review and sign-off.' },
  { to: '/desk', label: 'Potomac24 Daily Desk', icon: Sunrise, desc: 'Every hour: new stories from the Potomac24 list, written by the AI with pictures and categories, by section (News, Events, Funding) and day.' },
  { to: '/medtech-news', label: 'MedTech News Review', icon: HeartPulse, end: true, badge: 'medtech' as const, desc: 'AI-written drafts from the websites and posts of the people and organizations on the Maryland MedTech list.' },
  { to: '/medtech-news/desk', label: 'MedTech Daily Desk', icon: Stethoscope, desc: 'Everything found on the Maryland MedTech pages, by day: what was written, and what was left out because it does not look like news.' },
  { to: '/general', label: 'General News Review', icon: Globe2, end: true, badge: 'general' as const, desc: 'AI-written drafts from regional news websites in DC, Maryland, Virginia and Pennsylvania. Filter by state.' },
  { to: '/general/desk', label: 'General Daily Desk', icon: MapPinned, desc: 'Every hour, after the Potomac24 list: new stories from 40 regional news websites (DC, MD, VA, PA). Up to 10 drafts an hour; the rest wait with Write draft.' },
  { to: '/stories', label: 'Stories', icon: Layers, desc: 'Multi-outlet story clusters and cross-source composition.' },
  { to: '/write', label: 'From transcript', icon: ScrollText, desc: 'Turn meeting transcripts and photos into a ready-to-review draft.' },
  { to: '/record', label: 'Record & transcribe', icon: Mic, live: true, desc: 'Record or upload audio, get a clean transcript, polish it with AI and save it.' },
  { to: '/workspace', label: 'Workspace', icon: MessagesSquare, desc: 'Chat with the AI per event or interview: attach documents and hours-long recordings, find speakers, pull quotes, write and revise the article. Includes the recordings inbox.' },
  { to: '/sources', label: 'Sources', icon: Rss, end: true, desc: 'Free public news feeds. Paused in the hourly run unless switched on in Settings; you can still scan them here.' },
  { to: '/sources/potomac24', label: 'Potomac24 news', icon: ListChecks, desc: 'Scan Potomac24 organizations and inspect feed coverage.' },
  { to: '/radar', label: 'Scoop Radar', icon: Radar, section: 'intel', desc: 'Funding rounds (SEC Form D) and federal SBIR/STTR awards in the region, from public records, often before any press release. Write a brief in one click.' },
  { to: '/ecosystem', label: 'Ecosystem Map', icon: Network, section: 'intel', desc: "Who's who in the region's innovation scene: companies, founders, investors and programs, and how they connect. Ask it questions." },
  { to: '/maryland-medtech', label: 'Maryland MedTech', icon: HeartPulse, section: 'intel', desc: "The Who's Who of Maryland medtech: people, their organizations, LinkedIn profiles and every public social page." },
  { to: '/live', label: 'Live Event Desk', icon: Radio, section: 'intel', desc: 'Record an event and watch the AI flag announcements, numbers and quotes as they happen. The story is one click away when it ends.' },
  { to: '/funding', label: 'Funding', icon: HandCoins, section: 'community', desc: 'Grants, loans and investment programs in MD, DC, VA and PA, with apply links.' },
  { to: '/pitch-competitions', label: 'Pitch competitions', icon: Trophy, section: 'community', desc: 'Pitch competitions, demo days and startup contests in the region, with prizes and how to enter.' },
  { to: '/events', label: 'Events', icon: CalendarDays, section: 'community', desc: 'Upcoming networking events, meetups, workshops and conferences in the region, from Potomac24 organizations, Meetup and Eventbrite.' },
  { to: '/magazine', label: 'Magazine setup', icon: BookOpenText, section: 'publish', desc: 'Pick published Potomac24 stories by date, section and topic, then export them as a magazine (HTML, PDF or Word).' },
  { to: '/settings', label: 'Settings', icon: Settings, section: 'setup', desc: 'Edit versioned AI prompts and check API connections.' },
]

type NavItem = {
  to: string
  label: string
  icon: typeof Settings
  desc: string
  end?: boolean
  /** draft: Potomac24 drafts waiting (+ stories being written); medtech / general: that list's drafts waiting */
  badge?: 'draft' | 'medtech' | 'general'
  live?: boolean
  /** Menu group; items without one belong to the newsroom group at the top. */
  section?: 'intel' | 'community' | 'publish' | 'setup'
}

const SECTION_TITLE: Record<NonNullable<NavItem['section']>, string | null> = { intel: 'Intelligence', community: 'Community', publish: 'Publish', setup: null }

export function Layout({ onLogout }: { onLogout: () => void }) {
  const [palette, setPalette] = useState(false)
  const [mobileNav, setMobileNav] = useState(false)
  const location = useLocation()
  const counts = useQuery({ queryKey: ['article-counts', 'p24'], queryFn: () => api.articles({ size: 1, stream: 'p24' }), refetchInterval: 30_000 })
  const generalCounts = useQuery({ queryKey: ['article-counts', 'general'], queryFn: () => api.articles({ size: 1, stream: 'general' }), refetchInterval: 30_000 })
  const medtechCounts = useQuery({ queryKey: ['article-counts', 'medtech'], queryFn: () => api.articles({ size: 1, stream: 'medtech' }), refetchInterval: 30_000 })
  const writingNow = (useDraftJobs().data ?? []).filter(isWriting)
  const writingFor = (stream: NewsStream) => writingNow.filter((j) => (j.stream ?? 'p24') === stream).length
  // Each review page's badge: its own drafts waiting and its own stories being written.
  const badgeCounts = (item: NavItem) =>
    item.badge === 'general' || item.badge === 'medtech'
      ? { drafts: (item.badge === 'general' ? generalCounts : medtechCounts).data?.counts.draft ?? 0, writing: writingFor(item.badge) }
      : { drafts: counts.data?.counts.draft ?? 0, writing: writingFor('p24') }
  const recorder = useRecorder()
  const micLive = recorder.status === 'recording' || recorder.status === 'paused'
  const micBusy = recorder.parts.some((p) => p.status === 'waiting' || p.status === 'transcribing')

  const navTipDesc = (item: NavItem) => {
    if (item.live && micLive) return `${item.desc} (${recorder.status === 'paused' ? 'recording paused' : 'recording now'})`
    if (item.live && micBusy) return `${item.desc} (transcribing the recording)`
    if (!item.badge) return item.desc
    const { drafts, writing } = badgeCounts(item)
    if (writing === 0 && drafts === 0) return item.desc
    const parts: string[] = []
    if (drafts > 0) parts.push(`${drafts} waiting for review`)
    if (writing > 0) parts.push(`${writing} being written`)
    return `${item.desc} (${parts.join(', ')})`
  }

  const nav = (
    <nav className="flex flex-1 flex-col gap-1">
      {NAV.map((item, i) => (
        <Fragment key={item.to}>
        {item.section && item.section !== NAV[i - 1]?.section && (
          SECTION_TITLE[item.section] ? (
            <div className="mt-5 mb-1 px-3 font-mono text-[0.625rem] uppercase tracking-[0.18em] text-faint">{SECTION_TITLE[item.section]}</div>
          ) : (
            <div className="mx-3 my-3 border-t border-line-soft" />
          )
        )}
        <Tip tip={{ title: item.label, description: navTipDesc(item), side: 'right' }}>
          <NavLink
            to={item.to}
            end={item.end}
            onClick={() => setMobileNav(false)}
            className={({ isActive }) =>
              clsx(
                'group relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors',
                isActive ? 'bg-panel-2 text-ink' : 'text-muted hover:bg-panel-2/50 hover:text-ink',
              )
            }
          >
            {({ isActive }) => {
              const { drafts, writing } = item.badge ? badgeCounts(item) : { drafts: 0, writing: 0 }
              return (
              <>
                {isActive && <span className="absolute inset-y-2 -left-3 w-[3px] rounded-r bg-accent" />}
                <item.icon className={clsx('size-[18px]', isActive ? 'text-accent' : 'text-faint group-hover:text-muted')} />
                {item.label}
                {item.live && (micLive || micBusy) && (
                  <span className="ml-auto flex items-center" aria-label={micLive ? 'Recording' : 'Transcribing'}>
                    {micLive ? (
                      <span className={clsx('size-2 rounded-full bg-danger', recorder.status === 'recording' && 'animate-pulse')} />
                    ) : (
                      <LoaderCircle className="size-3 animate-spin text-accent" />
                    )}
                  </span>
                )}
                {item.badge && (writing > 0 || drafts > 0) && (
                  <span className="ml-auto flex items-center gap-1.5">
                    {writing > 0 && (
                      <span aria-label={`${writing} being written`} className="flex items-center gap-1 font-mono text-[0.6875rem] text-accent">
                        <LoaderCircle className="size-3 animate-spin" />{writing}
                      </span>
                    )}
                    {drafts > 0 && <span aria-label={`${drafts} waiting for review`} className="rounded-md bg-accent/15 px-1.5 py-0.5 font-mono text-[0.6875rem] text-accent">{drafts}</span>}
                  </span>
                )}
              </>
              )
            }}
          </NavLink>
        </Tip>
        </Fragment>
      ))}
    </nav>
  )

  return (
    <div className="press-bg flex min-h-full">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line-soft bg-canvas/80 px-3 py-5 backdrop-blur lg:flex">
        <Brand />
        <div className="-mx-3 mt-8 flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-3 pb-2">{nav}</div>
        <Tip tip={{ title: 'Sign out', description: 'Close your session and return to the login screen.', side: 'right' }}>
          <button onClick={onLogout} className="mt-2 flex w-full shrink-0 items-center gap-3 rounded-lg border-t border-line-soft px-3 py-2.5 text-sm text-faint hover:bg-panel-2/50 hover:text-ink">
            <LogOut className="size-[18px]" /> Sign out
          </button>
        </Tip>
      </aside>

      {mobileNav && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-canvas/70 backdrop-blur-sm" onClick={() => setMobileNav(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-64 flex-col border-r border-line bg-canvas px-3 py-5">
            <div className="flex items-center justify-between">
              <Brand />
              <Tip tip={{ title: 'Close menu', description: 'Dismiss the navigation drawer.' }}>
                <button aria-label="Close menu" onClick={() => setMobileNav(false)} className="p-2 text-muted"><X className="size-5" /></button>
              </Tip>
            </div>
            <div className="-mx-3 mt-8 flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain px-3 pb-2">{nav}</div>
            <Tip tip={{ title: 'Sign out', description: 'Close your session and return to the login screen.' }}>
              <button onClick={onLogout} className="mt-2 flex w-full shrink-0 items-center gap-3 rounded-lg border-t border-line-soft px-3 py-2.5 text-sm text-faint"><LogOut className="size-[18px]" /> Sign out</button>
            </Tip>
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line-soft bg-canvas/75 px-4 backdrop-blur sm:px-8">
          <Tip tip={{ title: 'Open menu', description: 'Show the navigation sidebar.' }}>
            <button aria-label="Open menu" className="-ml-1 p-1.5 text-muted lg:hidden" onClick={() => setMobileNav(true)}>
              <Menu className="size-5" />
            </button>
          </Tip>
          <div className="shrink-0 lg:hidden"><Brand compact /></div>
          <Tip
            tip={{
              title: 'Command menu',
              description: 'Search drafts, jump to any page, browse topics, or start article collection.',
              shortcut: 'Ctrl K',
              effect: 'hero',
              tone: 'info',
            }}
          >
            <button
              onClick={() => setPalette(true)}
              className="flex h-9 w-full max-w-sm min-w-0 items-center gap-2 rounded-lg border border-line bg-panel px-3 text-sm text-faint transition-colors hover:border-faint"
            >
              <Search className="size-4" />
              <span className="hidden sm:inline">Search drafts or jump to…</span>
              <kbd className="ml-auto hidden rounded border border-line px-1.5 font-mono text-[0.625rem] sm:inline">Ctrl K</kbd>
            </button>
          </Tip>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <WritingPill />
            <ThemeToggle className="shrink-0" />
          </div>
        </header>
        <main key={location.pathname} className="mx-auto w-full max-w-[1480px] flex-1 px-4 py-8 sm:px-8">
          <ErrorBoundary>
            <Suspense fallback={<PageLoading />}>
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>
      <CommandPalette open={palette} setOpen={setPalette} />
      <DraftJobsWatcher />
    </div>
  )
}

function Brand({ compact }: { compact?: boolean }) {
  return (
    <div className="px-2">
      <BrandLogo className={compact ? 'h-6' : 'h-9'} />
      {!compact && (
        <div className="mt-1.5 font-mono text-[0.625rem] uppercase tracking-[0.18em] text-faint">NewsAI · Editor's desk</div>
      )}
    </div>
  )
}

function PageLoading() {
  return (
    <div aria-busy="true" aria-label="Loading page" className="space-y-4">
      <Skeleton className="h-10 w-64" />
      <Skeleton className="h-5 w-96 max-w-full" />
      <div className="grid gap-3 pt-4 sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-32" />)}
      </div>
    </div>
  )
}
