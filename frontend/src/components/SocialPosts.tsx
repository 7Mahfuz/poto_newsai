/**
 * Review queue "Get social posts": reads today's LinkedIn and Facebook posts from the Potomac24 list through
 * Apify, merges posts about stories the desk already has, and writes drafts for the new ones.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, LoaderCircle, Share2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { ago, plural } from '../lib/format'
import type { SocialPlatform, SocialRun } from '../lib/types'
import { Button, Card } from './ui'

const useSocialStatus = () =>
  useQuery({
    queryKey: ['desk-social'],
    queryFn: api.socialStatus,
    refetchInterval: (q) => (q.state.data?.last?.status === 'running' ? 3000 : false),
  })

export function SocialPostsButton() {
  const [open, setOpen] = useState(false)
  const { data } = useSocialStatus()
  const running = data?.last?.status === 'running'
  const noPages = !!data && !data.pages.linkedin && !data.pages.facebook
  const reason = !data
    ? 'Checking whether social posts are set up…'
    : !data.configured
      ? 'Not set up yet: add APIFY_TOKEN (a free Apify account) on the server.'
      : noPages
        ? 'No organization on the Potomac24 list has a LinkedIn or Facebook page.'
        : running
          ? 'Social posts are being read. Their drafts appear under Being written.'
          : undefined
  return (
    <>
      <Button
        variant="outline"
        icon={running ? <LoaderCircle className="size-4 animate-spin" /> : <Share2 className="size-4" />}
        disabled={!!reason}
        disabledReason={reason}
        tip={{ title: 'Get social posts', description: "Read today's LinkedIn and Facebook posts from the Potomac24 list and write drafts for the news in them.", effect: 'ai' }}
        onClick={() => setOpen(true)}
      >
        {running ? 'Reading posts…' : 'Get social posts'}
      </Button>
      {open && data && <SocialDialog pages={data.pages} onClose={() => setOpen(false)} />}
    </>
  )
}

// Cost of one press, measured on the real list (2026-12-09). Facebook's actor charges for every page read, even
// one with no posts today, so it costs about four times LinkedIn and is off by default.
const CHOICES: { key: SocialPlatform; label: string; cost: string; note: string }[] = [
  { key: 'linkedin', label: 'LinkedIn', cost: 'about 1–2¢ a press', note: 'Most organizations post here first.' },
  { key: 'facebook', label: 'Facebook', cost: 'about 6¢ a press', note: 'Mostly the same posts as LinkedIn, but it gives the real link to the article.' },
]

function SocialDialog({ pages, onClose }: { pages: { linkedin: number; facebook: number }; onClose: () => void }) {
  const qc = useQueryClient()
  const ref = useRef<HTMLDialogElement>(null)
  const [chosen, setChosen] = useState<SocialPlatform[]>(pages.linkedin ? ['linkedin'] : ['facebook'])
  const toggle = (p: SocialPlatform) => setChosen((c) => (c.includes(p) ? c.filter((x) => x !== p) : [...c, p]))
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const start = useMutation({
    mutationFn: () => api.socialPosts(chosen),
    onSuccess: (run) => {
      qc.setQueryData(['desk-social'], (old: unknown) => ({ ...(old as object), last: run }))
      toast.success('Reading today’s social posts', {
        description: 'Apify takes a few minutes. The drafts then appear under Being written. You can keep working.',
      })
      onClose()
    },
    onError: (e: Error) => toast.error('Social posts weren’t read', { description: e.message }),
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
      aria-labelledby="social-title"
      className="m-auto w-[min(34rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      <div className="p-6">
        <div className="flex items-start justify-between gap-4">
          <h2 id="social-title" className="display text-xl font-semibold leading-tight">Get today’s social posts</h2>
          <Button size="sm" variant="ghost" aria-label="Close" onClick={close} icon={<X className="size-4" />} tip={{ title: 'Close', description: 'Nothing is read.', shortcut: 'Esc' }} />
        </div>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-muted">
          <li>Reads posts published <b className="text-ink">today</b> (Eastern time) from the Potomac24 list, through Apify.</li>
          <li>A post about a story the desk already has is added to that story as a source, so you get one draft, not two.</li>
          <li>New posts get a draft from the post and the article it links to. Short posts with no link wait on the Daily desk.</li>
          <li>Posts already read are skipped, so pressing it again later today only picks up new ones.</li>
        </ul>
        <fieldset className="mt-4 space-y-2">
          <legend className="mb-2 text-sm font-medium">Read from</legend>
          {CHOICES.map((c) => {
            const n = pages[c.key]
            return (
              <label key={c.key} className={clsx('flex gap-3 rounded-xl border p-3.5', n ? 'cursor-pointer border-line-soft hover:border-line' : 'cursor-not-allowed opacity-60')}>
                <input type="checkbox" className="mt-1 accent-[var(--c-accent)]" disabled={!n} checked={chosen.includes(c.key)} onChange={() => toggle(c.key)} />
                <span>
                  <span className="block text-sm font-medium">
                    {c.label} <span className="font-normal text-muted">· {n ? plural(n, 'page') : 'no pages on the list'} · {c.cost}</span>
                  </span>
                  <span className="mt-0.5 block text-xs text-muted">{c.note}</span>
                </span>
              </label>
            )
          })}
          <p className="text-xs text-faint">The free Apify credit is $5 a month: LinkedIn alone covers hundreds of presses.</p>
        </fieldset>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={start.isPending} tip={{ title: 'Cancel', description: 'Close without reading posts.' }}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={start.isPending}
            disabled={chosen.length === 0}
            disabledReason="Pick LinkedIn, Facebook or both."
            icon={<Share2 className="size-4" />}
            onClick={() => start.mutate()}
            tip={{ title: 'Read posts', description: 'Runs in the background (a few minutes).', effect: 'ai' }}
          >
            Read posts
          </Button>
        </div>
      </div>
    </dialog>
  )
}

function summary(run: SocialRun): string {
  if (run.status === 'running')
    return run.step === 'read' ? 'Reading today’s LinkedIn and Facebook posts through Apify (a few minutes)…' : 'Matching posts with the desk and starting the drafts…'
  if (run.status === 'failed') return `Social posts weren’t read: ${run.error ?? 'unknown error'}`
  const s = run.stats
  const parts = [
    s.posts ? `${plural(s.posts, 'post')} from today` : 'No new posts today',
    s.merged ? `${s.merged} added to stories the desk already had` : null,
    s.writing ? `${plural(s.writing, 'draft')} being written` : null,
    s.short ? `${s.short} short ${s.short === 1 ? 'post waits' : 'posts wait'} on the Daily desk` : null,
    s.seen ? `${s.seen} read before` : null,
    s.left ? `${s.left} more next time` : null,
  ].filter(Boolean)
  return `Social posts ${ago(run.finished_at!)}: ${parts.join(' · ')}.`
}

/** Progress of the last "Get social posts", shown above the queue. */
export function SocialStatusCard() {
  const qc = useQueryClient()
  const { data } = useSocialStatus()
  const run = data?.last ?? null
  const [hidden, setHidden] = useState<string | null>(null)
  const prev = useRef<SocialRun['status'] | undefined>(undefined)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    if (prev.current === 'running' && run?.status !== 'running') {
      for (const key of ['articles', 'article-counts', 'draft-jobs', 'desk']) qc.invalidateQueries({ queryKey: [key] })
    }
    prev.current = run?.status
  }, [run?.status, qc])

  if (!run || hidden === run.started_at) return null
  const recent = run.status === 'running' || (run.finished_at && now - new Date(run.finished_at).getTime() < 30 * 60_000)
  if (!recent) return null
  const u = run.usage
  return (
    <Card className="mb-4 flex items-start gap-3 px-5 py-3 text-sm text-muted">
      {run.status === 'running' ? (
        <LoaderCircle className="mt-0.5 size-4 shrink-0 animate-spin text-accent" />
      ) : run.status === 'failed' ? (
        <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
      ) : (
        <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" />
      )}
      <div className="flex-1" role="status">
        <p>{summary(run)}</p>
        {run.errors.length > 0 && run.status !== 'failed' && <p className="mt-1 text-xs text-danger">{run.errors.join(' ')}</p>}
        {u && u.used_usd !== null && (
          <p className="mt-1 text-xs text-faint">
            Apify this month: ${u.used_usd.toFixed(2)}
            {u.limit_usd ? ` of $${u.limit_usd.toFixed(2)}` : ''} used
            {u.resets_at ? `, resets ${new Date(u.resets_at).toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}` : ''}
            {u.total > 1 ? ` · ${u.working} of ${u.total} tokens working` : ''}.
          </p>
        )}
      </div>
      {run.status !== 'running' && (
        <button onClick={() => setHidden(run.started_at)} aria-label="Hide" className="grid size-7 place-items-center rounded-md text-faint hover:bg-panel-2 hover:text-ink">
          <X className="size-4" />
        </button>
      )}
    </Card>
  )
}
