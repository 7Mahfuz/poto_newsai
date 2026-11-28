import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Layers, LayoutDashboard, ListChecks, LoaderCircle, LogOut, Menu, Newspaper, Rss, ScrollText, Search, Settings, X } from 'lucide-react'
import { Suspense, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { api } from '../lib/api'
import { isActive, useDraftJobs } from '../lib/draftJobs'
import { CommandPalette } from './CommandPalette'
import { DraftJobsWatcher, WritingPill } from './DraftJobs'
import { ErrorBoundary } from './ErrorBoundary'
import { Skeleton } from './ui'
import { ThemeToggle } from './ThemeToggle'

const NAV = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, end: true },
  { to: '/queue', label: 'Review queue', icon: Newspaper, badge: 'draft' as const },
  { to: '/stories', label: 'Stories', icon: Layers },
  { to: '/write', label: 'From transcript', icon: ScrollText },
  { to: '/sources', label: 'Sources', icon: Rss, end: true },
  { to: '/sources/potomac24', label: 'Potomac24 news', icon: ListChecks },
  { to: '/settings', label: 'Settings', icon: Settings },
]

export function Layout({ onLogout }: { onLogout: () => void }) {
  const [palette, setPalette] = useState(false)
  const [mobileNav, setMobileNav] = useState(false)
  const location = useLocation()
  const counts = useQuery({ queryKey: ['article-counts'], queryFn: () => api.articles({ size: 1 }), refetchInterval: 30_000 })
  const drafts = counts.data?.counts.draft ?? 0
  const writing = (useDraftJobs().data ?? []).filter(isActive).length

  const nav = (
    <nav className="flex flex-1 flex-col gap-1">
      {NAV.map((item) => (
        <NavLink
          key={item.to}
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
          {({ isActive }) => (
            <>
              {isActive && <span className="absolute inset-y-2 -left-3 w-[3px] rounded-r bg-accent" />}
              <item.icon className={clsx('size-[18px]', isActive ? 'text-accent' : 'text-faint group-hover:text-muted')} />
              {item.label}
              {item.badge && (writing > 0 || drafts > 0) && (
                <span className="ml-auto flex items-center gap-1.5">
                  {writing > 0 && (
                    <span title={`${writing} being written`} className="flex items-center gap-1 font-mono text-[11px] text-accent">
                      <LoaderCircle className="size-3 animate-spin" />{writing}
                    </span>
                  )}
                  {drafts > 0 && <span title={`${drafts} waiting for review`} className="rounded-md bg-accent/15 px-1.5 py-0.5 font-mono text-[11px] text-accent">{drafts}</span>}
                </span>
              )}
            </>
          )}
        </NavLink>
      ))}
    </nav>
  )

  return (
    <div className="press-bg flex min-h-full">
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-line-soft bg-canvas/80 px-3 py-5 backdrop-blur lg:flex">
        <Brand />
        <div className="mt-8 flex flex-1 flex-col">{nav}</div>
        <button onClick={onLogout} className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-faint hover:bg-panel-2/50 hover:text-ink">
          <LogOut className="size-[18px]" /> Sign out
        </button>
      </aside>

      {mobileNav && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-canvas/70 backdrop-blur-sm" onClick={() => setMobileNav(false)} />
          <aside className="absolute inset-y-0 left-0 flex w-64 flex-col border-r border-line bg-canvas px-3 py-5">
            <div className="flex items-center justify-between">
              <Brand />
              <button aria-label="Close menu" onClick={() => setMobileNav(false)} className="p-2 text-muted"><X className="size-5" /></button>
            </div>
            <div className="mt-8 flex flex-1 flex-col">{nav}</div>
            <button onClick={onLogout} className="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-faint"><LogOut className="size-[18px]" /> Sign out</button>
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-line-soft bg-canvas/75 px-4 backdrop-blur sm:px-8">
          <button aria-label="Open menu" className="-ml-1 p-1.5 text-muted lg:hidden" onClick={() => setMobileNav(true)}>
            <Menu className="size-5" />
          </button>
          <div className="lg:hidden"><Brand compact /></div>
          <button
            onClick={() => setPalette(true)}
            className="flex h-9 w-full max-w-sm min-w-0 items-center gap-2 rounded-lg border border-line bg-panel px-3 text-sm text-faint transition-colors hover:border-faint"
          >
            <Search className="size-4" />
            <span className="hidden sm:inline">Search drafts or jump to…</span>
            <kbd className="ml-auto hidden rounded border border-line px-1.5 font-mono text-[10px] sm:inline">Ctrl K</kbd>
          </button>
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
    <div className="flex items-center gap-2.5 px-2">
      <div className="relative grid size-8 place-items-center rounded-lg bg-accent text-on-accent">
        <span className="display text-lg font-extrabold leading-none">N</span>
        <span className="absolute -right-1 -top-1 size-2.5 rounded-full border-2 border-canvas bg-info" />
      </div>
      {!compact && (
        <div className="leading-tight">
          <div className="display text-[17px] font-bold">NewsAI</div>
          <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-faint">Editor's desk</div>
        </div>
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
