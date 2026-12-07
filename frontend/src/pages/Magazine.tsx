import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowRight, ArrowUpRight, BookOpenText, CalendarDays, Check, ChevronDown, Newspaper, Plus, RotateCcw, Search, Star, Tags, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { toast } from 'sonner'
import { Button, Card, Empty, Input, PageHeader, SafeImg, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import {
  DEFAULT_FILTERS, MAX_ISSUE_STORIES, RANGE_PRESETS, categoryRows, defaultSettings, rangeFor, storyDate, useDebounced, useSessionState,
} from '../lib/magazine'
import type { IssueSettings, MagazineFilters, TermRow } from '../lib/magazine'
import type { MagazinePost } from '../lib/types'
import { MagazineBuilder } from './MagazineBuilder'

const PAGE_SIZE = 24

/** Magazine setup: pick published Potomac24 stories with filters, then build and export an issue. */
export function Magazine() {
  const [step, setStep] = useSessionState<'pick' | 'build'>('magazine.step', 'pick')
  const [picked, setPicked] = useSessionState<MagazinePost[]>('magazine.picked', [])
  const [savedSettings, setSettings] = useSessionState<IssueSettings>('magazine.settings', defaultSettings)
  // Settings saved before a field existed (e.g. the cover options) get its default.
  const settings = useMemo(() => ({ ...defaultSettings(), ...savedSettings }), [savedSettings])
  const activeStep = picked.length === 0 ? 'pick' : step

  const toggle = (post: MagazinePost) =>
    setPicked((list) => {
      if (list.some((p) => p.id === post.id)) return list.filter((p) => p.id !== post.id)
      if (list.length >= MAX_ISSUE_STORIES) {
        toast.error(`An issue holds up to ${MAX_ISSUE_STORIES} stories`)
        return list
      }
      return [...list, post]
    })

  return (
    <div className={clsx(activeStep === 'pick' && picked.length > 0 && 'pb-28')}>
      <PageHeader
        eyebrow="Publish · Potomac24"
        title="Magazine setup"
        actions={<Stepper step={activeStep} count={picked.length} onStep={setStep} />}
      >
        Find stories published on potomac24.com by date, section, tag or topic, tick the ones you want, then lay them out as a
        magazine and export it as HTML, PDF or Word.
      </PageHeader>

      {activeStep === 'pick' ? (
        <PickStep picked={picked} onToggle={toggle} setPicked={setPicked} />
      ) : (
        <MagazineBuilder
          picked={picked}
          setPicked={setPicked}
          settings={settings}
          setSettings={setSettings}
          onBack={() => setStep('pick')}
        />
      )}

      {activeStep === 'pick' && picked.length > 0 && (
        <PickBar count={picked.length} onClear={() => setPicked([])} onBuild={() => setStep('build')} />
      )}
    </div>
  )
}

function Stepper({ step, count, onStep }: { step: 'pick' | 'build'; count: number; onStep: (s: 'pick' | 'build') => void }) {
  const items = [
    { id: 'pick' as const, n: 1, label: 'Pick stories' },
    { id: 'build' as const, n: 2, label: count ? `Build & export (${count})` : 'Build & export' },
  ]
  return (
    <div role="tablist" aria-label="Steps" className="inline-flex rounded-xl border border-line bg-panel-2/60 p-1">
      {items.map((it) => (
        <button
          key={it.id}
          role="tab"
          aria-selected={step === it.id}
          disabled={it.id === 'build' && count === 0}
          title={it.id === 'build' && count === 0 ? 'Pick at least one story first' : undefined}
          onClick={() => onStep(it.id)}
          className={clsx(
            'flex h-9 items-center gap-2 rounded-lg px-3.5 text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50',
            step === it.id ? 'bg-panel font-medium text-ink shadow-sm' : 'text-muted hover:text-ink',
          )}
        >
          <span className={clsx('grid size-5 place-items-center rounded-full font-mono text-[0.6875rem]', step === it.id ? 'bg-accent text-on-accent' : 'bg-panel-2 text-faint')}>
            {it.n}
          </span>
          {it.label}
        </button>
      ))}
    </div>
  )
}

function PickStep({
  picked,
  onToggle,
  setPicked,
}: {
  picked: MagazinePost[]
  onToggle: (p: MagazinePost) => void
  setPicked: (fn: (list: MagazinePost[]) => MagazinePost[]) => void
}) {
  const [filters, setFilters] = useSessionState<MagazineFilters>('magazine.filters', DEFAULT_FILTERS)
  const set = (patch: Partial<MagazineFilters>) => setFilters((f) => ({ ...f, ...patch }))
  const q = useDebounced(filters.q.trim(), 450)
  const range = rangeFor(filters)
  const badRange = Boolean(range.from && range.to && range.from > range.to)

  const taxonomy = useQuery({ queryKey: ['magazine-taxonomy'], queryFn: api.magazineTaxonomy, staleTime: 10 * 60_000 })
  const catRows = useMemo(() => categoryRows(taxonomy.data?.categories ?? []), [taxonomy.data])
  const tagRows = useMemo<TermRow[]>(() => (taxonomy.data?.tags ?? []).map((t) => ({ id: t.id, name: t.name, depth: 0, count: t.count })), [taxonomy.data])
  const names = useMemo(() => new Map([...catRows, ...tagRows].map((r) => [r.id, r.name])), [catRows, tagRows])

  const params = {
    after: range.from,
    before: range.to,
    categories: [...filters.categories].sort((a, b) => a - b).join(','),
    tags: [...filters.tags].sort((a, b) => a - b).join(','),
    q,
  }
  const posts = useInfiniteQuery({
    queryKey: ['magazine-posts', params],
    queryFn: ({ pageParam }) => api.magazinePosts({ ...params, page: pageParam, per_page: PAGE_SIZE }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.page < last.total_pages ? last.page + 1 : undefined),
    enabled: !badRange,
    staleTime: 60_000,
  })
  const shown = useMemo(() => {
    const seen = new Set<number>()
    return (posts.data?.pages ?? []).flatMap((p) => p.items).filter((p) => (seen.has(p.id) ? false : (seen.add(p.id), true)))
  }, [posts.data])
  const total = posts.data?.pages[0]?.total ?? null
  const pickedIds = useMemo(() => new Set(picked.map((p) => p.id)), [picked])
  const allShownPicked = shown.length > 0 && shown.every((p) => pickedIds.has(p.id))
  const filtered = filters.q.trim() || filters.categories.length || filters.tags.length || filters.preset !== DEFAULT_FILTERS.preset

  const pickAllShown = () =>
    setPicked((list) => {
      const have = new Set(list.map((p) => p.id))
      const add = shown.filter((p) => !have.has(p.id))
      const room = MAX_ISSUE_STORIES - list.length
      if (add.length > room) toast.warning(`Only ${room} more fit: an issue holds up to ${MAX_ISSUE_STORIES} stories`)
      return [...list, ...add.slice(0, Math.max(0, room))]
    })
  const unpickShown = () => setPicked((list) => list.filter((p) => !shown.some((s) => s.id === p.id)))

  return (
    <>
      <Card className="mb-6 space-y-4 p-4 sm:p-5">
        <div className="flex flex-wrap items-center gap-3">
          <CalendarDays className="size-4 shrink-0 text-faint" aria-hidden />
          <div role="radiogroup" aria-label="Published" className="flex flex-wrap gap-1.5">
            {RANGE_PRESETS.map((p) => (
              <button
                key={p.id}
                role="radio"
                aria-checked={filters.preset === p.id}
                onClick={() => {
                  // Custom starts from the range that was showing, so it can be nudged instead of retyped.
                  if (p.id === 'custom' && filters.preset !== 'custom') {
                    const r = rangeFor(filters)
                    set({ preset: 'custom', from: r.from ?? '', to: r.to ?? '' })
                  } else set({ preset: p.id })
                }}
                className={clsx(
                  'h-8 rounded-lg border px-3 text-[0.8125rem] transition-colors',
                  filters.preset === p.id ? 'border-accent/50 bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:border-faint hover:text-ink',
                )}
              >
                {p.label}
              </button>
            ))}
          </div>
          {filters.preset === 'custom' && (
            <div className="flex items-center gap-2 text-sm text-muted">
              <Input type="date" aria-label="From" value={filters.from} max={filters.to || undefined} onChange={(e) => set({ from: e.target.value })} className="h-8 w-40" />
              to
              <Input type="date" aria-label="To" value={filters.to} min={filters.from || undefined} onChange={(e) => set({ to: e.target.value })} className="h-8 w-40" />
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
            <Input
              type="search"
              aria-label="Search topic"
              placeholder="Search a topic, name or place… e.g. grant, Baltimore, AI"
              value={filters.q}
              onChange={(e) => set({ q: e.target.value })}
              className="pl-9"
            />
          </div>
          <TermMenu
            label="Sections"
            icon={<Newspaper className="size-4" />}
            rows={catRows}
            loading={taxonomy.isLoading}
            selected={filters.categories}
            onChange={(categories) => set({ categories })}
            help="A section includes its sub-sections. Several sections show stories from any of them."
          />
          <TermMenu
            label="Tags"
            icon={<Tags className="size-4" />}
            rows={tagRows}
            loading={taxonomy.isLoading}
            selected={filters.tags}
            onChange={(tags) => set({ tags })}
            help="Few stories are tagged on the site yet, so tags narrow results a lot."
          />
          {filtered && (
            <Button size="sm" variant="ghost" icon={<RotateCcw className="size-3.5" />} onClick={() => setFilters(DEFAULT_FILTERS)}>
              Reset
            </Button>
          )}
        </div>

        {(filters.categories.length > 0 || filters.tags.length > 0) && (
          <div className="flex flex-wrap gap-1.5">
            {filters.categories.map((id) => (
              <FilterChip key={`c${id}`} label={names.get(id) ?? `Section ${id}`} onRemove={() => set({ categories: filters.categories.filter((c) => c !== id) })} />
            ))}
            {filters.tags.map((id) => (
              <FilterChip key={`t${id}`} label={`#${(names.get(id) ?? String(id)).replace(/^#/, '')}`} onRemove={() => set({ tags: filters.tags.filter((t) => t !== id) })} />
            ))}
          </div>
        )}
        {taxonomy.isError && <p className="text-xs text-danger">Couldn't load sections and tags: {(taxonomy.error as Error).message}</p>}
      </Card>

      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted" aria-live="polite">
          {badRange
            ? 'The start date is after the end date.'
            : posts.isLoading
              ? 'Searching potomac24.com…'
              : total === null
                ? ''
                : `${plural(total, 'story', 'stories')} found${shown.length < total ? ` · showing ${shown.length}` : ''}`}
          {picked.length > 0 && <span className="text-accent"> · {picked.length} picked</span>}
        </p>
        {shown.length > 0 && (
          <Button size="sm" variant="ghost" icon={allShownPicked ? <X className="size-3.5" /> : <Check className="size-3.5" />} onClick={allShownPicked ? unpickShown : pickAllShown}>
            {allShownPicked ? 'Unpick all shown' : 'Pick all shown'}
          </Button>
        )}
      </div>

      {posts.isError ? (
        <Card className="flex flex-wrap items-center justify-between gap-3 px-5 py-4 text-sm">
          <span>
            <span className="font-medium text-danger">Couldn't load stories.</span> <span className="text-muted">{(posts.error as Error).message}</span>
          </span>
          <Button size="sm" onClick={() => posts.refetch()}>Try again</Button>
        </Card>
      ) : posts.isLoading ? (
        <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-80" />)}
        </div>
      ) : shown.length === 0 && !badRange ? (
        <Empty icon={<BookOpenText className="size-6" />} title="No stories match">
          Try a wider date range, fewer sections or a shorter search.
        </Empty>
      ) : (
        <>
          <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
            {shown.map((p) => (
              <StoryCard key={p.id} post={p} picked={pickedIds.has(p.id)} onToggle={() => onToggle(p)} />
            ))}
          </div>
          {posts.hasNextPage && (
            <div className="mt-6 flex justify-center">
              <Button onClick={() => posts.fetchNextPage()} loading={posts.isFetchingNextPage}>
                Load more stories
              </Button>
            </div>
          )}
        </>
      )}
    </>
  )
}

function FilterChip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-accent/25 bg-accent/10 py-0.5 pl-2 pr-1 text-xs text-accent">
      {label}
      <button type="button" onClick={onRemove} aria-label={`Remove ${label}`} className="rounded p-0.5 hover:bg-accent/15">
        <X className="size-3" />
      </button>
    </span>
  )
}

function TermMenu({
  label,
  icon,
  rows,
  selected,
  onChange,
  loading,
  help,
}: {
  label: string
  icon: ReactNode
  rows: TermRow[]
  selected: number[]
  onChange: (ids: number[]) => void
  loading: boolean
  help: string
}) {
  const [open, setOpen] = useState(false)
  const [find, setFind] = useState('')
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])
  const visible = find.trim() ? rows.filter((r) => r.name.toLowerCase().includes(find.trim().toLowerCase())) : rows
  const toggle = (id: number) => onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id])

  return (
    <div className="relative" ref={box}>
      <Button size="md" icon={icon} onClick={() => setOpen((o) => !o)} aria-expanded={open} className={clsx(selected.length > 0 && 'border-accent/50 text-accent')}>
        {label}
        {selected.length > 0 && <span className="rounded bg-accent/15 px-1.5 font-mono text-[0.6875rem]">{selected.length}</span>}
        <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
      </Button>
      {open && (
        <div className="absolute right-0 z-30 mt-2 w-80 rounded-xl border border-line bg-panel p-2 shadow-2xl motion-safe:animate-dialog-in">
          {rows.length > 12 && (
            <Input autoFocus placeholder={`Find ${label.toLowerCase()}…`} value={find} onChange={(e) => setFind(e.target.value)} className="mb-2 h-8" />
          )}
          <div className="max-h-80 overflow-y-auto">
            {loading ? (
              <p className="p-3 text-sm text-muted">Loading…</p>
            ) : visible.length === 0 ? (
              <p className="p-3 text-sm text-muted">Nothing found.</p>
            ) : (
              visible.map((r) => (
                <label
                  key={r.id}
                  className="flex cursor-pointer items-center gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-panel-2"
                  style={{ paddingLeft: `${0.5 + (find ? 0 : r.depth) * 1.1}rem` }}
                >
                  <input type="checkbox" checked={selected.includes(r.id)} onChange={() => toggle(r.id)} className="size-4 accent-[var(--c-accent)]" />
                  {r.special && <Star className="size-3.5 text-accent" />}
                  <span className={clsx('flex-1 truncate', r.depth === 0 && !find && 'font-medium')}>{r.name}</span>
                  <span className="font-mono text-[0.6875rem] text-faint">{r.count}</span>
                </label>
              ))
            )}
          </div>
          <div className="mt-2 flex items-center justify-between gap-2 border-t border-line-soft px-1 pt-2">
            <p className="text-[0.6875rem] leading-snug text-faint">{help}</p>
            {selected.length > 0 && (
              <Button size="sm" variant="ghost" onClick={() => onChange([])}>Clear</Button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function StoryCard({ post, picked, onToggle }: { post: MagazinePost; picked: boolean; onToggle: () => void }) {
  return (
    <Card className={clsx('flex flex-col overflow-hidden transition-shadow', picked && 'ring-2 ring-accent')}>
      <div className="relative aspect-[16/9] bg-panel-2">
        {post.image ? (
          <SafeImg src={post.image} className="size-full object-cover" />
        ) : (
          <div className="grid size-full place-items-center bg-gradient-to-br from-panel-2 to-line-soft text-faint">
            <Newspaper className="size-10" />
          </div>
        )}
        {post.editors_pick && (
          <span className="absolute left-3 top-3 inline-flex items-center gap-1 rounded-lg bg-panel/90 px-2 py-1 font-mono text-[0.6875rem] text-accent shadow-sm backdrop-blur">
            <Star className="size-3" /> Editor's pick
          </span>
        )}
        <label className="absolute right-3 top-3 flex size-8 cursor-pointer items-center justify-center rounded-lg bg-panel/90 shadow-sm backdrop-blur">
          <input type="checkbox" checked={picked} onChange={onToggle} aria-label={`Pick “${post.title}”`} className="size-4 accent-[var(--c-accent)]" />
        </label>
      </div>
      <div className="flex flex-1 flex-col p-5">
        <div className="truncate font-mono text-[0.6875rem] uppercase tracking-[0.12em] text-faint">
          {post.section} · {storyDate(post.date)}
        </div>
        <h3 className="display mt-1 line-clamp-3 text-lg font-semibold leading-snug">{post.title}</h3>
        {post.excerpt && <p className="mt-2 line-clamp-3 text-sm leading-relaxed text-muted">{post.excerpt}</p>}
        <div className="mt-auto flex items-center justify-between gap-2 pt-4">
          <a href={post.link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[0.8125rem] text-muted hover:text-accent">
            Open on potomac24.com <ArrowUpRight className="size-3.5" />
          </a>
          <Button size="sm" variant={picked ? 'primary' : 'outline'} icon={picked ? <Check className="size-3.5" /> : <Plus className="size-3.5" />} onClick={onToggle}>
            {picked ? 'Picked' : 'Pick'}
          </Button>
        </div>
      </div>
    </Card>
  )
}

function PickBar({ count, onClear, onBuild }: { count: number; onClear: () => void; onBuild: () => void }) {
  return createPortal(
    <div className="fixed inset-x-0 bottom-0 z-30 flex justify-center px-4 pb-4">
      <div className="flex w-full max-w-2xl flex-wrap items-center gap-3 rounded-2xl border border-line bg-panel px-4 py-3 shadow-2xl motion-safe:animate-dialog-in">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{plural(count, 'story', 'stories')} picked</p>
          <p className="text-xs text-faint">Your picks stay while you change filters. Up to {MAX_ISSUE_STORIES} in one issue.</p>
        </div>
        <Button size="sm" variant="ghost" onClick={onClear}>Clear</Button>
        <Button size="sm" variant="primary" icon={<ArrowRight className="size-3.5" />} onClick={onBuild}>
          Build magazine
        </Button>
      </div>
    </div>,
    document.body,
  )
}
