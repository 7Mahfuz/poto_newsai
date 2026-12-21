import { clsx } from 'clsx'
import { Check, CircleAlert } from 'lucide-react'
import { motion } from 'motion/react'
import type { Run } from '../lib/types'

const DESK_STEPS = [
  { key: 'scan', label: 'Read Potomac24 list', stat: (s: Stats) => s.scan?.new, unit: 'new items', detail: (s: Stats) => s.scan && `${s.scan.orgs ?? 0} organizations · ${s.scan.queued ?? 0} to write · ${s.scan.older ?? 0} older` },
  { key: 'write', label: 'Write drafts', stat: (s: Stats) => s.write?.written, unit: 'drafts', detail: (s: Stats) => s.write && `${s.write.waiting ?? 0} waiting · ${s.write.skipped ?? 0} skipped · ${s.write.failed ?? 0} failed` },
  { key: 'cards', label: 'Funding · Pitch · Events', stat: (s: Stats) => s.cards?.written, unit: 'stories', detail: (s: Stats) => s.cards && `from approved cards · ${s.cards.waiting ?? 0} waiting · ${s.cards.failed ?? 0} failed` },
] as const

const GENERAL_STEPS = [
  { key: 'general_scan', label: 'Read General News', stat: (s: Stats) => s.general_scan?.new, unit: 'new stories', detail: (s: Stats) => s.general_scan && `${s.general_scan.orgs ?? 0} websites (DC, MD, VA, PA) · ${s.general_scan.queued ?? 0} to write` },
  { key: 'general_write', label: 'Write General drafts', stat: (s: Stats) => s.general_write?.written, unit: 'drafts', detail: (s: Stats) => s.general_write && (s.general_write.ai_busy ? `AI busy: waits for the next check · ${s.general_write.waiting ?? 0} waiting` : `${s.general_write.waiting ?? 0} waiting · ${s.general_write.failed ?? 0} failed`) },
] as const

const FREE_STEPS = [
  { key: 'fetch', label: 'Pull wires', stat: (s: Stats) => s.fetch?.new_articles, unit: 'new items', detail: (s: Stats) => s.fetch && `${s.fetch.sources_checked} sources checked` },
  { key: 'extract', label: 'Read articles', stat: (s: Stats) => s.extract?.extracted, unit: 'full texts', detail: (s: Stats) => s.extract && `${s.extract.via_apify ? `${s.extract.via_apify} blocked pages read via Apify · ` : ''}${s.extract.summary_only ?? 0} summary-only · ${s.extract.failed} skipped` },
  { key: 'cluster', label: 'Match stories', stat: (s: Stats) => s.cluster?.new_clusters, unit: 'new stories', detail: (s: Stats) => s.cluster && `${s.cluster.clustered} articles · ${s.cluster.embeddings} embeddings` },
  { key: 'generate', label: 'Write drafts', stat: (s: Stats) => s.generate?.generated, unit: 'drafts', detail: (s: Stats) => s.generate && `${s.generate.ready_clusters} ready · ${s.generate.failed} failed` },
] as const

type Stats = Record<string, Record<string, number | string | boolean>>

export function PipelineStepper({ run }: { run: Run | undefined }) {
  const stats: Stats = run?.stats ?? {}
  const running = run?.status === 'running'
  // The free public sources (fetch … generate) only show when this run read them.
  const free = Boolean(stats.fetch) || ['fetch', 'extract', 'cluster', 'generate'].includes(run?.current_step ?? '')
  // General News (regional websites) shows when this run read it.
  const general = Boolean(stats.general_scan) || ['general_scan', 'general_write'].includes(run?.current_step ?? '')
  const STEPS = [...DESK_STEPS, ...(general ? GENERAL_STEPS : []), ...(free ? FREE_STEPS : [])]
  const currentIdx = running ? STEPS.findIndex((s) => s.key === run?.current_step) : STEPS.length

  return (
    <ol className={clsx("grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line-soft bg-line-soft md:grid-cols-3", free ? 'xl:grid-cols-5' : general && 'xl:grid-cols-5')}>
      {STEPS.map((step, i) => {
        const done = !running ? Boolean(run) : i < currentIdx
        const active = running && i === currentIdx
        const errs = (run?.errors ?? []).filter((e) => e.step === step.key).length
        const value = step.stat(stats)
        return (
          <li key={step.key} className={clsx('relative bg-panel p-4 sm:p-5', active && 'bg-panel-2')}>
            {active && (
              <motion.span
                layoutId="stepper-glow"
                className="absolute inset-x-0 top-0 h-[2px] bg-accent"
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.6 }}
                style={{ transformOrigin: 'left' }}
              />
            )}
            <div className="flex items-center gap-2">
              <span
                className={clsx(
                  'grid size-5 place-items-center rounded-full border text-[0.625rem]',
                  active && 'border-accent text-accent',
                  done && !errs && 'border-success/50 bg-success/15 text-success',
                  done && errs > 0 && 'border-accent/50 bg-accent/10 text-accent',
                  !active && !done && 'border-line text-faint',
                )}
              >
                {active ? <span className="size-1.5 animate-pulse-dot rounded-full bg-accent" /> : done ? errs ? <CircleAlert className="size-3" /> : <Check className="size-3" /> : i + 1}
              </span>
              <span className={clsx('text-[0.8125rem] font-medium', active ? 'text-accent' : 'text-muted')}>{step.label}</span>
            </div>
            <div className="mt-3 flex items-baseline gap-2">
              <span className="display text-3xl font-bold tabular-nums">{value ?? (active ? '…' : '—')}</span>
              <span className="text-xs text-faint">{step.unit}</span>
            </div>
            <div className="mt-1 truncate font-mono text-[0.6875rem] text-faint">
              {step.detail(stats) || (active ? 'working…' : 'waiting')}
              {errs > 0 && <span className="text-accent"> · {errs} issue{errs > 1 ? 's' : ''}</span>}
            </div>
          </li>
        )
      })}
    </ol>
  )
}
