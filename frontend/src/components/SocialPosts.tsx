/**
 * "Get social posts": reads the chosen days' LinkedIn and Facebook posts from the Potomac24 or Maryland MedTech list through
 * Apify, merges posts about stories the desk already has, and writes drafts for the new ones.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, LoaderCircle, Share2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { ago, plural } from '../lib/format'
import { useOrgChoice } from '../lib/grabOrgs'
import { STREAM } from '../lib/streams'
import type { NewsStream, SocialPlatform, SocialRun } from '../lib/types'
import { OrgPicker } from './OrgPicker'
import { Button, Card } from './ui'

const useSocialStatus = (stream: NewsStream) =>
  useQuery({
    queryKey: ['desk-social', stream],
    queryFn: () => api.socialStatus(stream),
    refetchInterval: (q) => (q.state.data?.last?.status === 'running' ? 3000 : false),
  })

/** The newsroom's today (Eastern time), as YYYY-MM-DD. */
const easternDay = (d: Date = new Date()) =>
  new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d)

const dayText = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(y, m - 1, day).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
}

/** "today", "Tue, Dec 8" or "Tue, Dec 8 – today". */
export function socialRangeText(from: string, to: string, today = easternDay()): string {
  const one = (d: string) => (d === today ? 'today' : d === dayBefore(today) ? 'yesterday' : dayText(d))
  return from === to ? one(from) : `${one(from)} – ${one(to)}`
}

const dayBefore = (d: string) => {
  const [y, m, day] = d.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, day - 1)).toISOString().slice(0, 10)
}

const MAX_DAYS = 7 // the server reads at most a week per press (Apify cost)
const daysIn = (from: string, to: string) => Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000) + 1

export function SocialPostsButton({ stream, from, to, onStarted }: { stream: NewsStream; from: string; to: string; onStarted?: () => void }) {
  const [open, setOpen] = useState(false)
  const { data } = useSocialStatus(stream)
  const running = data?.last?.status === 'running'
  const noPages = !!data && !data.pages.linkedin && !data.pages.facebook
  const reason = !data
    ? 'Checking whether social posts are set up…'
    : !data.configured
      ? 'Not set up yet: add APIFY_TOKEN (a free Apify account) on the server.'
      : noPages
        ? `Nobody on ${STREAM[stream].list} has a LinkedIn or Facebook page.`
        : running
          ? 'Social posts are being read. Their drafts appear under Being written.'
          : daysIn(from, to) > MAX_DAYS
            ? `Pick at most ${MAX_DAYS} days in the dates below: reading posts costs Apify credit for every day.`
            : undefined
  const rangeText = socialRangeText(from, to)
  return (
    <>
      <Button
        variant="outline"
        icon={running ? <LoaderCircle className="size-4 animate-spin" /> : <Share2 className="size-4" />}
        disabled={!!reason}
        disabledReason={reason}
        tip={{ title: 'Get social posts', description: `Read the LinkedIn and Facebook posts published ${rangeText === 'today' ? 'today' : `on ${rangeText}`} (the dates below) from ${STREAM[stream].list} and write drafts for the news in them.`, effect: 'ai' }}
        onClick={() => setOpen(true)}
      >
        {running ? 'Reading posts…' : 'Get social posts'}
      </Button>
      {open && data && <SocialDialog stream={stream} pages={data.pages} from={from} to={to} rangeText={rangeText} onStarted={onStarted} onClose={() => setOpen(false)} />}
    </>
  )
}

// Cost of one press, measured on the real list (2026-12-09). Facebook's actor charges for every page read, even
// one with no posts today, so it costs about four times LinkedIn and is off by default.
const CHOICES: { key: SocialPlatform; label: string; cost: [p24: string, medtech: string]; note: string }[] = [
  { key: 'linkedin', label: 'LinkedIn', cost: ['about 1–2¢ a press', 'a few cents a press'], note: 'Most organizations post here first.' },
  { key: 'facebook', label: 'Facebook', cost: ['about 6¢ a press', 'about 15¢ a press'], note: 'Mostly the same posts as LinkedIn, but it gives the real link to the article.' },
]

function SocialDialog({ stream, pages: allPages, from, to, rangeText, onStarted, onClose }: { stream: NewsStream; pages: { linkedin: number; facebook: number }; from: string; to: string; rangeText: string; onStarted?: () => void; onClose: () => void }) {
  const days = daysIn(from, to)
  const qc = useQueryClient()
  const ref = useRef<HTMLDialogElement>(null)
  // Only the organizations chosen under News from (all of them by default).
  const orgs = useOrgChoice(stream)
  const pages = orgs.all
    ? allPages
    : { linkedin: orgs.chosen.filter((o) => o.linkedin).length, facebook: orgs.chosen.filter((o) => o.facebook).length }
  const [picked, setChosen] = useState<SocialPlatform[]>(allPages.linkedin ? ['linkedin'] : ['facebook'])
  const chosen = picked.filter((p) => pages[p] > 0)
  const toggle = (p: SocialPlatform) => setChosen((c) => (c.includes(p) ? c.filter((x) => x !== p) : [...c, p]))
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const start = useMutation({
    mutationFn: () => api.socialPosts(chosen, from, to, orgs.ids, stream),
    onSuccess: (run) => {
      qc.setQueryData(['desk-social', stream], (old: unknown) => ({ ...(old as object), last: run }))
      onStarted?.()
      toast.success(`Reading social posts from ${rangeText}`, {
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
          <h2 id="social-title" className="display text-xl font-semibold leading-tight">Get social posts from {rangeText}</h2>
          <Button size="sm" variant="ghost" aria-label="Close" onClick={close} icon={<X className="size-4" />} tip={{ title: 'Close', description: 'Nothing is read.', shortcut: 'Esc' }} />
        </div>
        <ul className="mt-3 list-disc space-y-1.5 pl-5 text-sm text-muted">
          <li>Reads posts published <b className="text-ink">{rangeText === 'today' ? 'today' : `on ${rangeText}`}</b> (Eastern time) from <b className="text-ink">{orgs.all ? STREAM[stream].list : orgs.label}</b>, through Apify. Change the dates on the queue to read other days.</li>
          <li>A post about a story the desk already has is added to that story as a source, so you get one draft, not two.</li>
          <li>New posts get a draft from the post and the article it links to. Short posts with no link wait on the {STREAM[stream].desk}.</li>
          {stream === 'medtech' && <li>Greetings, team photos and other posts that aren't news are not written. They wait on the {STREAM[stream].desk} too.</li>}
          <li>Posts already read are skipped, so pressing it again later only picks up new ones.</li>
          {days > 1 && <li>Reading {days} days costs about {days} times as much as one day.</li>}
        </ul>
        <div className="mt-4">
          <OrgPicker stream={stream} compact social />
        </div>
        <fieldset className="mt-4 space-y-2">
          <legend className="mb-2 text-sm font-medium">Read from</legend>
          {CHOICES.map((c) => {
            const n = pages[c.key]
            return (
              <label key={c.key} className={clsx('flex gap-3 rounded-xl border p-3.5', n ? 'cursor-pointer border-line-soft hover:border-line' : 'cursor-not-allowed opacity-60')}>
                <input type="checkbox" className="mt-1 accent-[var(--c-accent)]" disabled={!n} checked={chosen.includes(c.key)} onChange={() => toggle(c.key)} />
                <span>
                  <span className="block text-sm font-medium">
                    {c.label} <span className="font-normal text-muted">· {n ? plural(n, 'page') : orgs.all ? 'no pages on the list' : 'none of the chosen organizations has one'} · {c.cost[stream === 'medtech' ? 1 : 0]}</span>
                  </span>
                  <span className="mt-0.5 block text-xs text-muted">{c.note}</span>
                </span>
              </label>
            )
          })}
          <p className="text-xs text-faint">Costs are for one day. The free Apify credit is $5 a month{stream === 'medtech' ? ' and both lists share it.' : ': LinkedIn alone covers hundreds of presses.'}</p>
        </fieldset>
        <div className="mt-6 flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={start.isPending} tip={{ title: 'Cancel', description: 'Close without reading posts.' }}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={start.isPending}
            disabled={chosen.length === 0}
            disabledReason={pages.linkedin || pages.facebook ? 'Pick LinkedIn, Facebook or both.' : 'None of the chosen organizations has a LinkedIn or Facebook page. Choose others under News from.'}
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

function summary(run: SocialRun, desk: string): string {
  const started = easternDay(new Date(run.started_at)) // runs from before dates could be chosen read their own day
  const range = socialRangeText(run.date_from ?? started, run.date_to ?? run.date_from ?? started)
  const fromRange = range === 'today' ? 'from today' : `from ${range}`
  if (run.status === 'running')
    return run.step === 'read' ? `Reading LinkedIn and Facebook posts ${fromRange} through Apify (a few minutes)…` : 'Matching posts with the desk and starting the drafts…'
  if (run.status === 'failed') return `Social posts weren’t read: ${run.error ?? 'unknown error'}`
  const s = run.stats
  const parts = [
    s.posts ? `${plural(s.posts, 'post')} ${fromRange}` : `No new posts ${fromRange}`,
    s.merged ? `${s.merged} added to stories the desk already had` : null,
    s.writing ? `${plural(s.writing, 'draft')} being written` : null,
    s.short ? `${s.short} short ${s.short === 1 ? 'post waits' : 'posts wait'} on the ${desk}` : null,
    s.not_news ? `${s.not_news} not written because ${s.not_news === 1 ? "it doesn't" : "they don't"} look like news` : null,
    s.seen ? `${s.seen} read before` : null,
    s.left ? `${s.left} more next time` : null,
  ].filter(Boolean)
  const names = run.org_names ?? []
  const who = names.length ? ` (${names.length <= 2 ? names.join(' and ') : `${names.length} organizations`})` : ''
  return `Social posts${who} ${ago(run.finished_at!)}: ${parts.join(' · ')}.`
}

/** Progress of the last "Get social posts", shown above the queue. */
export function SocialStatusCard({ stream }: { stream: NewsStream }) {
  const qc = useQueryClient()
  const { data } = useSocialStatus(stream)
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
        <p>{summary(run, STREAM[stream].desk)}</p>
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
