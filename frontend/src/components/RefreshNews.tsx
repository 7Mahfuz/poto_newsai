import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { ago, plural } from '../lib/format'
import type { DeskRefresh, RefreshMode } from '../lib/types'
import { Button, Card } from './ui'

const MODES: { key: RefreshMode; title: string; body: string }[] = [
  {
    key: 'new',
    title: 'Just new ones',
    body: 'Reads the Potomac24 list again and writes drafts only for news that has no draft yet. Existing drafts stay as they are. Cheapest.',
  },
  {
    key: 'full',
    title: 'Full refresh',
    body: 'Reads the list again, deletes these days’ drafts that are still waiting for review, and writes every story again from scratch. Approved, published and rejected stories are kept. Uses the most AI.',
  },
]

const useRefreshStatus = () =>
  useQuery({
    queryKey: ['desk-refresh'],
    queryFn: api.deskRefreshStatus,
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 3000 : false),
  })

/** "Refresh news" for the chosen days, with the two choices. */
export function RefreshNewsButton({ from, to, rangeText }: { from: string; to: string; rangeText: string }) {
  const [open, setOpen] = useState(false)
  const running = useRefreshStatus().data?.status === 'running'
  return (
    <>
      <Button
        variant="primary"
        icon={<RefreshCw className={clsx('size-4', running && 'animate-spin')} />}
        disabled={running}
        disabledReason="A refresh is running. Its drafts appear under Being written."
        tip={{ title: 'Refresh news', description: `Read the Potomac24 list again and write drafts for ${rangeText}: just the new ones, or a full rewrite.`, effect: 'ai' }}
        onClick={() => setOpen(true)}
      >
        {running ? 'Refreshing…' : 'Refresh news'}
      </Button>
      {open && <RefreshDialog from={from} to={to} rangeText={rangeText} onClose={() => setOpen(false)} />}
    </>
  )
}

function RefreshDialog({ from, to, rangeText, onClose }: { from: string; to: string; rangeText: string; onClose: () => void }) {
  const qc = useQueryClient()
  const ref = useRef<HTMLDialogElement>(null)
  const [mode, setMode] = useState<RefreshMode>('new')
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const start = useMutation({
    mutationFn: () => api.deskRefresh({ date_from: from, date_to: to, mode }),
    onSuccess: (state) => {
      qc.setQueryData(['desk-refresh'], state)
      toast.success(mode === 'full' ? 'Full refresh started' : 'Looking for new stories', {
        description: 'Reading the list takes about a minute, then the drafts appear under Being written. You can keep working.',
      })
      onClose()
    },
    onError: (e: Error) => toast.error("The refresh didn't start", { description: e.message }),
  })
  const close = () => !start.isPending && onClose()
  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => e.target === e.currentTarget && close()}
      aria-labelledby="refresh-title"
      className="m-auto w-[min(34rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      <div className="p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="refresh-title" className="display text-xl font-semibold leading-tight">Refresh news for {rangeText}</h2>
            <p className="mt-1 text-sm text-muted">
              News counts for a day by its publish date (Eastern time). Items with no date are left on the Daily desk.
            </p>
          </div>
          <Button size="sm" variant="ghost" aria-label="Close" onClick={close} icon={<X className="size-4" />} tip={{ title: 'Close', description: 'Nothing is refreshed.', shortcut: 'Esc' }} />
        </div>
        <div className="mt-4 space-y-2" role="radiogroup" aria-label="How to refresh">
          {MODES.map((m) => (
            <label
              key={m.key}
              className={clsx(
                'flex cursor-pointer gap-3 rounded-xl border p-3.5 transition-colors',
                mode === m.key ? (m.key === 'full' ? 'border-danger/50 bg-danger/5' : 'border-accent/50 bg-accent/5') : 'border-line-soft hover:border-line',
              )}
            >
              <input type="radio" name="refresh-mode" className="mt-1 accent-[var(--c-accent)]" checked={mode === m.key} onChange={() => setMode(m.key)} />
              <span>
                <span className="block text-sm font-medium">{m.title}</span>
                <span className="mt-0.5 block text-xs text-muted">{m.body}</span>
              </span>
            </label>
          ))}
        </div>
        {mode === 'full' && (
          <p className="mt-3 flex gap-2 text-xs text-danger">
            <CircleAlert className="mt-px size-3.5 shrink-0" /> Edits you made to drafts still in review for {rangeText} will be lost.
          </p>
        )}
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={start.isPending} tip={{ title: 'Cancel', description: 'Close without refreshing.' }}>
            Cancel
          </Button>
          <Button
            variant={mode === 'full' ? 'danger' : 'primary'}
            loading={start.isPending}
            icon={<RefreshCw className="size-4" />}
            onClick={() => start.mutate()}
            tip={{ title: mode === 'full' ? 'Delete and rewrite' : 'Write the new ones', description: 'Runs in the background (a few minutes for many stories).', effect: 'ai' }}
          >
            {mode === 'full' ? 'Delete and rewrite' : 'Write the new ones'}
          </Button>
        </div>
      </div>
    </dialog>
  )
}

const dayText = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(y, m - 1, day).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/** Progress of the last refresh, shown above the queue. */
export function RefreshStatus() {
  const qc = useQueryClient()
  const { data } = useRefreshStatus()
  const [hidden, setHidden] = useState<string | null>(null)
  const prev = useRef<DeskRefresh['status'] | undefined>(undefined)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    if (prev.current === 'running' && data?.status !== 'running') {
      for (const key of ['articles', 'article-counts', 'draft-jobs', 'desk']) qc.invalidateQueries({ queryKey: [key] })
    }
    prev.current = data?.status
  }, [data?.status, qc])

  if (!data || hidden === data.started_at) return null
  const recent = data.status === 'running' || (data.finished_at && now - new Date(data.finished_at).getTime() < 30 * 60_000)
  if (!recent) return null
  const days = data.date_from === data.date_to ? dayText(data.date_from) : `${dayText(data.date_from)} – ${dayText(data.date_to)}`
  const s = data.stats
  let text: string
  if (data.status === 'running')
    text = data.step === 'scan' ? `Refreshing ${days}: reading the Potomac24 list (about a minute)…` : `Refreshing ${days}: starting the drafts…`
  else if (data.status === 'failed') text = `The refresh of ${days} failed: ${data.error ?? 'unknown error'}`
  else {
    const parts = [
      `${plural(s.new ?? 0, 'new item')} found`,
      s.removed ? `${plural(s.removed, 'draft')} deleted` : null,
      `${plural(s.writing ?? 0, 'draft')} being written`,
      s.kept ? `${s.kept} already had a draft` : null,
      s.left ? `${s.left} more left for the next refresh` : null,
    ].filter(Boolean)
    text = `${data.mode === 'full' ? 'Full refresh' : 'Refresh'} of ${days} ${ago(data.finished_at!)}: ${parts.join(' · ')}.`
  }
  return (
    <Card className="mb-4 flex items-center gap-3 px-5 py-3 text-sm text-muted">
      {data.status === 'running' ? (
        <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" />
      ) : data.status === 'failed' ? (
        <CircleAlert className="size-4 shrink-0 text-danger" />
      ) : (
        <CircleCheck className="size-4 shrink-0 text-success" />
      )}
      <span role="status" className="flex-1">{text}</span>
      {data.status !== 'running' && (
        <button onClick={() => setHidden(data.started_at)} aria-label="Hide" className="grid size-7 place-items-center rounded-md text-faint hover:bg-panel-2 hover:text-ink">
          <X className="size-4" />
        </button>
      )}
    </Card>
  )
}
