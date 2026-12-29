/**
 * Maryland MedTech list: how many stories were written so far from a leader's or organization's pages. Hovering (or
 * pressing) the number opens them in three tabs: In review, Checked and All.
 */
import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Newspaper } from 'lucide-react'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'
import { Link } from 'react-router-dom'
import { ago, plural } from '../lib/format'
import { medtechApi } from '../lib/medtech'
import type { MedtechStory } from '../lib/medtech'
import { saveReviewQueue } from '../lib/reviewQueue'
import { streamOf } from '../lib/streams'
import { HOVER_OPEN_DELAY_MS, computeTooltipPosition } from '../lib/tooltipModel'
import { Tip } from './Tooltip'
import { Skeleton, StatusPill } from './ui'

const CLOSE_MS = 220 // time to move from the number into the list

const TABS = [
  { key: 'draft', label: 'In review', none: 'Nothing new to open.', has: (s: MedtechStory) => s.status === 'draft' && !s.checked },
  { key: 'checked', label: 'Checked', none: 'No opened drafts waiting for a decision.', has: (s: MedtechStory) => s.checked },
  { key: '', label: 'All', none: '', has: () => true },
] as const

/** The key starts with "articles", so the counts are read again whenever a story is written, opened, moved or deleted. */
const useMedtechNews = () => useQuery({ queryKey: ['articles', 'medtech-news'], queryFn: medtechApi.news, refetchInterval: 60_000 })

export function NewsCount({ kind, id, name }: { kind: 'person' | 'org'; id: number; name: string }) {
  const q = useMedtechNews()
  if (q.isPending) return <Skeleton className="h-7 w-16" />
  if (!q.data)
    return (
      <Tip tip={{ title: "The news count didn't load", description: `${q.error?.message ?? ''} Press to try again.` }}>
        <button type="button" onClick={(e) => { e.stopPropagation(); q.refetch() }} className="h-7 text-xs text-danger hover:underline">Try again</button>
      </Tip>
    )
  const stories = q.data[`medtech-${kind}-${id}`] ?? []
  if (!stories.length)
    return (
      <Tip tip={{ title: 'No news yet', description: `No story has been written from ${name}'s own pages.` }}>
        <span className="inline-flex h-7 items-center whitespace-nowrap px-2 text-xs text-faint">No news</span>
      </Tip>
    )
  return <Stories stories={stories} name={name} />
}

function Stories({ stories, name }: { stories: MedtechStory[]; name: string }) {
  const [open, setOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const card = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const titleId = useId()

  const later = (value: boolean, ms: number) => (e: PointerEvent) => {
    if (e.pointerType === 'touch') return // a tap opens it, a tap outside closes it
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setOpen(value), ms)
  }
  useEffect(() => () => window.clearTimeout(timer.current), [])

  // A popover shows above everything, also above the source list window, and stays usable there (it is inside it).
  useLayoutEffect(() => {
    const el = card.current
    const from = button.current
    if (!open || !el || !from) return
    el.showPopover()
    const a = from.getBoundingClientRect()
    const pos = computeTooltipPosition(a, { width: el.offsetWidth, height: el.offsetHeight }, { width: window.innerWidth, height: window.innerHeight }, 'bottom')
    el.style.left = `${pos.x}px`
    el.style.top = `${pos.y}px`
    const onScroll = (e: Event) => !el.contains(e.target as Node) && setOpen(false)
    const close = () => setOpen(false)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', close)
    return () => {
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  return (
    // The row behind opens the leader or organization when pressed: presses in here are not for it.
    <div className="w-fit" onClick={(e) => e.stopPropagation()} onPointerLeave={later(false, CLOSE_MS)}>
      <button
        ref={button}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={`${plural(stories.length, 'story', 'stories')} from ${name}`}
        onPointerEnter={later(true, HOVER_OPEN_DELAY_MS)}
        onClick={() => { window.clearTimeout(timer.current); setOpen(true) }}
        className={clsx('inline-flex h-7 items-center gap-1.5 whitespace-nowrap rounded-lg border px-2 text-xs font-medium transition-colors', open ? 'border-accent bg-accent/10 text-ink' : 'border-line bg-panel text-muted hover:border-accent hover:text-ink')}
      >
        <Newspaper className="size-3.5" /> <span className="tabular-nums text-accent">{stories.length}</span> news
      </button>
      {open && (
        <div
          ref={card}
          popover="auto"
          role="dialog"
          aria-labelledby={titleId}
          onPointerEnter={() => window.clearTimeout(timer.current)}
          onToggle={(e) => e.newState === 'closed' && setOpen(false)} // Esc or a press outside
          className="fixed inset-auto m-0 w-[min(26rem,calc(100vw-1.5rem))] rounded-xl border border-line bg-panel p-0 text-left text-ink shadow-2xl"
        >
          <StoryList stories={stories} name={name} titleId={titleId} />
        </div>
      )}
    </div>
  )
}

function StoryList({ stories, name, titleId }: { stories: MedtechStory[]; name: string; titleId: string }) {
  const lists = TABS.map((t) => stories.filter(t.has))
  const [tab, setTab] = useState(() => lists.findIndex((l) => l.length > 0)) // the first with something in it
  return (
    <>
      <p id={titleId} className="truncate px-4 pt-3 text-sm font-semibold">News from {name}</p>
      <div role="tablist" aria-label="Which news" className="flex gap-1 border-b border-line-soft px-3 pt-1">
        {TABS.map((t, i) => (
          <button key={t.key} type="button" role="tab" aria-selected={tab === i} onClick={() => setTab(i)}
            className={clsx('-mb-px border-b-2 px-2 py-2 text-[0.8125rem] transition-colors', tab === i ? 'border-accent font-medium text-ink' : 'border-transparent text-muted hover:text-ink')}>
            {t.label} <span className="tabular-nums text-accent">{lists[i].length}</span>
          </button>
        ))}
      </div>
      {/* All three lie on top of each other, so the window keeps its size when the tab changes. */}
      <div className="grid">
        {TABS.map((t, i) => (
          <div key={t.key} role="tabpanel" aria-label={t.label} className={clsx('col-start-1 row-start-1 max-h-72 overflow-y-auto overscroll-contain', tab !== i && 'invisible')}>
            {lists[i].length === 0 && <p className="px-4 py-4 text-sm text-muted">{t.none}</p>}
            <ul className="divide-y divide-line-soft">
              {lists[i].map((s) => (
                <li key={s.id}>
                  <Link
                    to={`/review/${s.id}`}
                    onClick={() => // Previous / Next on the story go through this list
                      saveReviewQueue({ stream: s.stream, url: `${streamOf(s.stream).path}?status=${t.key}&days=all`, ids: lists[i].filter((x) => x.stream === s.stream).map((x) => x.id) })}
                    className="block px-4 py-2.5 hover:bg-panel-2 focus-visible:bg-panel-2"
                  >
                    <span className="line-clamp-2 text-sm leading-snug">{s.headline}</span>
                    <span className="mt-1 flex items-center gap-2 text-xs text-muted">
                      {t.key === '' && <StatusPill status={s.status} checked={s.checked} />}
                      Written {ago(s.created_at)}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </>
  )
}
