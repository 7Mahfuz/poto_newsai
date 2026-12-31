/**
 * "News from: all 87 organizations ▾" — which organizations Refresh news / Get news / Get social posts read.
 * A dropdown with a search box and a tick per organization; the choice is kept in this browser (lib/grabOrgs).
 */
import { clsx } from 'clsx'
import { Building2, Check, ChevronDown, Search, X } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useAutoNews } from '../lib/deskSettings'
import { useOrgChoice } from '../lib/grabOrgs'
import type { NewsOrg, NewsStream, Region } from '../lib/types'
import { Tip } from './Tooltip'

/** General News: what kind of source it is. */
const KIND_NAME: Record<string, string> = { news: 'news', university: 'university', business: 'business', government: 'government', funding: 'funding', search: 'news search' }
const REGION_NAME: Record<Region, string> = { DC: 'Washington, DC', MD: 'Maryland', VA: 'Virginia', PA: 'Pennsylvania' }

/** filters: the page also shows only the drafts of the ticked ones (the review pages). */
export function OrgPicker({ stream, compact = false, social = false, filters = false }: { stream: NewsStream; compact?: boolean; social?: boolean; filters?: boolean }) {
  const c = useOrgChoice(stream)
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const box = useRef<HTMLDivElement>(null)
  const search = useRef<HTMLInputElement>(null)
  const panelId = useId()
  const general = stream === 'general'
  const noun = general ? 'website' : 'organization'

  useEffect(() => {
    if (!open) return
    search.current?.focus()
    const away = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false)
    const esc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault() // inside a dialog: close the list, not the dialog
        e.stopPropagation()
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', away)
    box.current?.addEventListener('keydown', esc)
    const el = box.current
    return () => {
      document.removeEventListener('mousedown', away)
      el?.removeEventListener('keydown', esc)
    }
  }, [open])

  const shown = useMemo(() => {
    const words = q.trim().toLowerCase()
    return words ? c.orgs.filter((o) => o.name.toLowerCase().includes(words)) : c.orgs
  }, [q, c.orgs])
  const groups = useMemo(() => {
    if (!general) return [{ key: '', title: '', orgs: shown }]
    return (Object.keys(REGION_NAME) as Region[])
      .map((r) => ({ key: r, title: REGION_NAME[r], orgs: shown.filter((o) => o.region === r) }))
      .filter((g) => g.orgs.length)
  }, [shown, general])

  const picked = new Set(c.ids)
  const toggle = (o: NewsOrg) => {
    const next = new Set(c.all ? [] : c.ids)
    if (next.has(o.id)) next.delete(o.id)
    else next.add(o.id)
    c.set([...next])
  }
  const tickShown = () => c.set([...new Set([...(c.all ? [] : c.ids), ...shown.map((o) => o.id)])])

  const value = c.loading ? 'Loading…' : c.label.charAt(0).toUpperCase() + c.label.slice(1)
  const buttons = `Refresh news${general ? ' / Get news' : ', Get social posts'}`
  const auto = useAutoNews(stream)
  const how = auto
    ? `The hourly check always reads every ${noun}, whatever you tick.`
    : 'Nothing is read by itself: news comes in only when you press those buttons.'
  const tipText = filters
    ? `Shows only the drafts from the ${noun}s you tick here, and ${buttons} read only them. ${how} Your choice is kept in this browser.`
    : `${buttons} read only the ${noun}s you tick here. ${how} Your choice is kept in this browser.`

  return (
    <div ref={box} className={clsx('relative', !compact && 'mb-4')}>
      <Tip tip={{ title: filters ? `Which ${noun}s to show and read` : `Which ${noun}s to read`, description: tipText }}>
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={panelId}
          onClick={() => setOpen((v) => !v)}
          className={clsx(
            'flex h-9 max-w-full items-center gap-2 rounded-lg border px-3 text-sm transition-colors',
            c.all ? 'border-line bg-panel text-muted hover:text-ink' : 'border-accent/50 bg-accent/10 text-ink',
            compact && 'w-full',
          )}
        >
          <Building2 className="size-4 shrink-0" aria-hidden />
          <span className="shrink-0 text-muted">News from</span>
          <span className="truncate font-medium text-ink">{value}</span>
          <ChevronDown className={clsx('ml-auto size-4 shrink-0 transition-transform', open && 'rotate-180')} aria-hidden />
        </button>
      </Tip>
      {open && (
        <div
          id={panelId}
          role="dialog"
          aria-label={`Choose ${noun}s`}
          className={clsx(
            'mt-1.5 overflow-hidden rounded-xl border border-line bg-panel',
            // in a dialog the list opens in place (a dialog would clip a floating one)
            compact ? 'w-full' : 'absolute left-0 z-40 w-[min(24rem,calc(100vw-2rem))] shadow-2xl motion-safe:animate-dialog-in',
          )}
        >
          <div className="relative border-b border-line-soft p-2">
            <Search className="pointer-events-none absolute left-4.5 top-1/2 size-4 -translate-y-1/2 text-faint" />
            <input
              ref={search}
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder={`Search ${c.orgs.length || ''} ${noun}s`}
              aria-label={`Search ${noun}s`}
              className="h-9 w-full rounded-lg bg-panel-2/60 pl-9 pr-3 text-sm outline-none placeholder:text-faint focus:ring-2 focus:ring-accent/40"
            />
          </div>
          <label className={clsx('flex cursor-pointer items-center gap-3 border-b border-line-soft px-4 py-2.5 text-sm', c.all && 'bg-accent/5')}>
            <input type="radio" className="accent-[var(--c-accent)]" checked={c.all} onChange={() => c.set([])} />
            <span className="flex-1">
              <span className="font-medium">All {noun}s</span>
              <span className="block text-xs text-muted">{filters ? 'Show and read' : 'Read'} every one on the list ({c.orgs.length}).</span>
            </span>
          </label>
          <div className={clsx('overflow-y-auto py-1', compact ? 'max-h-56' : 'max-h-72')} role="group" aria-label={`${noun}s`}>
            {c.loading && <p className="px-4 py-3 text-sm text-muted">Loading the list…</p>}
            {!c.loading && shown.length === 0 && <p className="px-4 py-3 text-sm text-muted">No {noun} matches “{q}”.</p>}
            {groups.map((g) => (
              <div key={g.key}>
                {g.title && <p className="px-4 pb-1 pt-2 text-[0.6875rem] font-medium uppercase tracking-wide text-faint">{g.title}</p>}
                {g.orgs.map((o) => (
                  <label key={o.id} className="flex cursor-pointer items-center gap-3 px-4 py-1.5 text-sm hover:bg-panel-2">
                    <input type="checkbox" className="accent-[var(--c-accent)]" checked={picked.has(o.id)} onChange={() => toggle(o)} />
                    <span className="min-w-0 flex-1 truncate">{o.name}</span>
                    {general && o.kind && <span className="shrink-0 text-[0.6875rem] text-faint">{KIND_NAME[o.kind] ?? ''}</span>}
                    {!general && (
                      <span className="shrink-0 text-[0.6875rem] text-faint">
                        {[o.feeds ? 'website' : null, social && o.linkedin ? 'LinkedIn' : null, social && o.facebook ? 'Facebook' : null].filter(Boolean).join(' · ') || (social ? 'no pages' : '')}
                      </span>
                    )}
                  </label>
                ))}
              </div>
            ))}
          </div>
          <div className="flex items-center justify-between gap-2 border-t border-line-soft px-3 py-2 text-xs">
            <span className="text-muted">{c.all ? `All ${c.orgs.length} chosen` : `${c.ids.length} of ${c.orgs.length} chosen`}</span>
            <span className="flex gap-1">
              {q && shown.length > 0 && (
                <button type="button" onClick={tickShown} className="rounded-md px-2 py-1 text-accent hover:bg-panel-2">
                  Tick these {shown.length}
                </button>
              )}
              {!c.all && (
                <button type="button" onClick={() => c.set([])} className="flex items-center gap-1 rounded-md px-2 py-1 text-muted hover:bg-panel-2 hover:text-ink">
                  <X className="size-3" /> Clear
                </button>
              )}
              <button type="button" onClick={() => setOpen(false)} className="flex items-center gap-1 rounded-md bg-accent px-2.5 py-1 font-medium text-on-accent hover:bg-accent-hover">
                <Check className="size-3" /> Done
              </button>
            </span>
          </div>
        </div>
      )}
    </div>
  )
}
