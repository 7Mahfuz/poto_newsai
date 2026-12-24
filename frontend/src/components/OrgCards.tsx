/**
 * Potomac24 and MedTech News Review, and the dashboard: one card per organization on the list, with how many drafts are waiting in review (all days).
 * Pressing a card shows exactly those drafts.
 */
import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Layers } from 'lucide-react'
import { useState } from 'react'
import { api, mediaUrl } from '../lib/api'
import { ago, plural } from '../lib/format'
import type { NewsStream, OrgDrafts } from '../lib/types'
import { Tip } from './Tooltip'
import { Button, Skeleton } from './ui'

/** The key starts with "articles", so the counts are read again whenever a draft is written, moved or deleted. */
export const useOrgDrafts = (stream: NewsStream, enabled = true) =>
  useQuery({ queryKey: ['articles', 'by-org', stream], queryFn: () => api.orgDrafts(stream), refetchInterval: 60_000, enabled })

const initials = (name: string) =>
  name
    .split(/[\s@]+/)
    .filter((w) => /^[A-Z]/i.test(w) && !/^(the|of|and|for|at|inc)$/i.test(w))
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join('')

function Logo({ src, name }: { src: string | null; name: string }) {
  const [broken, setBroken] = useState<string | null>(null)
  if (!src || broken === src)
    return <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-panel-2 text-xs font-semibold text-muted">{initials(name)}</span>
  return (
    <img
      src={mediaUrl(src)}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setBroken(src)}
      className="size-9 shrink-0 rounded-lg border border-line-soft bg-white object-contain"
    />
  )
}

const base = 'flex w-full min-w-0 items-center gap-3 rounded-xl border p-3 text-left transition-colors'
const look = (active: boolean) => (active ? 'border-accent bg-accent/10' : 'border-line-soft bg-panel hover:border-faint')

export function OrgCards({ stream, chosen, all, dense = false, onPick }: { stream: NewsStream; chosen: string[]; all: boolean; dense?: boolean; onPick: (id: string | null) => void }) {
  const q = useOrgDrafts(stream)
  // dense: beside another column (the dashboard)
  const grid = clsx('grid grid-cols-1 gap-2.5 sm:grid-cols-2', dense ? '2xl:grid-cols-3' : 'lg:grid-cols-3 xl:grid-cols-4')
  if (q.isPending)
    return (
      <div className={clsx('mb-6', grid)} aria-hidden>
        {Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-[3.875rem]" />)}
      </div>
    )
  if (!q.data)
    return (
      <div className="mb-6 flex flex-wrap items-center gap-3 rounded-xl border border-line-soft bg-panel px-4 py-3 text-sm text-muted" role="alert">
        The organizations didn't load: {q.error?.message}
        <Button size="sm" tip={{ title: 'Try again', description: 'Read the organizations and their draft counts again.' }} onClick={() => q.refetch()}>Try again</Button>
      </div>
    )
  const d = q.data
  // The MedTech list has about 150 people and organizations: only those with drafts (or chosen) get a card.
  const cards = stream === 'medtech' ? d.orgs.filter((o) => o.drafts > 0 || chosen.includes(o.id)) : d.orgs
  const quiet = d.orgs.length - cards.length
  return (
    <section aria-label="Organizations" className="mb-6">
      <div className={grid}>
        <Tip tip={{ title: 'All organizations', description: `Show every draft waiting in review, from all days (${d.total}).` }}>
          <button type="button" aria-pressed={all} onClick={() => onPick(null)} className={clsx(base, 'h-full', look(all))}>
            <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-panel-2 text-muted"><Layers className="size-4" /></span>
            <Text name="All organizations" n={d.total} note={null} />
          </button>
        </Tip>
        {cards.map((o) => <OrgCard key={o.id} o={o} active={!all && chosen.includes(o.id)} onPick={onPick} />)}
      </div>
      {quiet > 0 && <p className="mt-2 text-xs text-faint">{plural(quiet, 'other person or organization', 'other people and organizations')} on the list {quiet === 1 ? 'has' : 'have'} no drafts right now.</p>}
      {d.other > 0 && (
        <p className="mt-2 text-xs text-faint">
          {plural(d.other, 'draft')} {d.other === 1 ? "isn't" : "aren't"} from an organization on the list: recordings, transcripts, funding cards and organizations taken off it.
        </p>
      )}
    </section>
  )
}

function OrgCard({ o, active, onPick }: { o: OrgDrafts['orgs'][number]; active: boolean; onPick: (id: string | null) => void }) {
  return (
    <Tip
      tip={{
        title: o.name,
        description: active
          ? 'Showing only this organization. Press again to show all of them.'
          : o.drafts
            ? `Show ${o.drafts === 1 ? 'its draft' : `its ${o.drafts} drafts`} waiting in review, from all days.`
            : 'No drafts in review right now. Press to choose it, then get its news under Filters & refresh.',
      }}
    >
      <button type="button" aria-pressed={active} onClick={() => onPick(active ? null : o.id)} className={clsx(base, 'h-full', look(active))}>
        <Logo src={o.logo} name={o.name} />
        <Text name={o.name} n={o.drafts} note={o.latest_at ? ago(o.latest_at) : null} />
      </button>
    </Tip>
  )
}

function Text({ name, n, note }: { name: string; n: number; note: string | null }) {
  return (
    <>
      <span className="min-w-0 flex-1">
        <span className="line-clamp-2 text-sm font-medium leading-snug text-ink">{name}</span>
        <span className="block truncate text-xs text-muted">{n ? `${n === 1 ? 'draft' : 'drafts'} ${note ? `· ${note}` : 'in review'}` : 'No drafts'}</span>
      </span>
      <span className={clsx('shrink-0 font-mono text-lg tabular-nums', n ? 'text-accent' : 'text-faint')}>{n}</span>
    </>
  )
}
