import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, LoaderCircle, RefreshCw, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { ago, plural } from '../lib/format'
import { useAutoNews } from '../lib/deskSettings'
import { useOrgChoice } from '../lib/grabOrgs'
import type { DeskRefresh, NewsStream, RefreshMode } from '../lib/types'
import { OrgPicker } from './OrgPicker'
import { Button, Card } from './ui'

/** What a refresh reads: the Potomac24 list, or the General News websites (DC, MD, VA, PA). */
const SOURCE: Record<NewsStream, { what: string; cap: number; label: string; busy: string }> = {
  p24: { what: 'the Potomac24 list', cap: 30, label: 'Refresh news', busy: 'Refreshing…' },
  medtech: { what: 'the Maryland MedTech list', cap: 30, label: 'Refresh news', busy: 'Refreshing…' },
  // General News is not read automatically: this button is the only way new stories come in.
  general: { what: 'the General News sources (news, universities, business and government in DC, Maryland, Virginia and Pennsylvania)', cap: 15, label: 'Get news', busy: 'Getting news…' },
}

const modes = (stream: NewsStream, from: string): { key: RefreshMode; title: string; body: string }[] => [
  {
    key: 'new',
    title: 'Just new ones',
    body: `Reads ${from} again and writes drafts only for news that has no draft yet (up to ${SOURCE[stream].cap} at a time). Existing drafts stay as they are. Cheapest.${stream === 'general' ? ' Only startup, university and business stories are written, the last 24 hours first. If there is room, important ones from the week before are added.' : ''}`,
  },
  {
    key: 'full',
    title: 'Full refresh',
    body:
      stream === 'general'
        ? `Clears these days at once for ${from}: their website news and the drafts still waiting for review. Then reads the websites again and writes every story from scratch. Approved, published and rejected stories are kept. Uses the most AI.`
        : `Clears these days at once for ${from}: their website news, LinkedIn and Facebook posts, and the drafts still waiting for review. Then reads the websites and the posts again (posts: the last ${SOCIAL_DAYS} days at most, uses Apify credit) and writes every story from scratch. Approved, published and rejected stories are kept. Uses the most AI.`,
  },
]

const SOCIAL_DAYS = 7 // the server reads at most a week of posts per press (Apify cost)

const useRefreshStatus = (stream: NewsStream) =>
  useQuery({
    queryKey: ['desk-refresh', stream],
    queryFn: () => api.deskRefreshStatus(stream),
    refetchInterval: (q) => (q.state.data?.status === 'running' ? 3000 : false),
  })

/** "Refresh news" for the chosen days, with the two choices. */
/** onStarted: the refresh began (the page can show those days, so the new drafts appear by themselves). */
export function RefreshNewsButton({ from, to, rangeText, stream = 'p24', onStarted }: { from: string; to: string; rangeText: string; stream?: NewsStream; onStarted?: () => void }) {
  const [open, setOpen] = useState(false)
  const running = useRefreshStatus(stream).data?.status === 'running'
  const orgs = useOrgChoice(stream)
  const auto = useAutoNews(stream)
  return (
    <>
      <Button
        variant="primary"
        icon={<RefreshCw className={clsx('size-4', running && 'animate-spin')} />}
        disabled={running}
        disabledReason={`${stream === 'general' ? 'News is being fetched' : 'A refresh is running'}. Its drafts appear under Being written.`}
        tip={{
          title: SOURCE[stream].label,
          description: `${auto ? "News is checked every hour. Don't want to wait? Press this" : "News isn't fetched automatically. Press this"} to read ${orgs.all ? SOURCE[stream].what : orgs.label} now and write drafts for ${rangeText}: just the new ones, or a full rewrite. Choose which ones under News from.`,
          effect: 'ai',
        }}
        onClick={() => setOpen(true)}
      >
        {running ? SOURCE[stream].busy : SOURCE[stream].label}
      </Button>
      {open && <RefreshDialog from={from} to={to} rangeText={rangeText} stream={stream} onStarted={onStarted} onClose={() => setOpen(false)} />}
    </>
  )
}

function RefreshDialog({ from, to, rangeText, stream, onStarted, onClose }: { from: string; to: string; rangeText: string; stream: NewsStream; onStarted?: () => void; onClose: () => void }) {
  const qc = useQueryClient()
  const ref = useRef<HTMLDialogElement>(null)
  const [mode, setMode] = useState<RefreshMode>('new')
  const orgs = useOrgChoice(stream)
  const fromText = orgs.all ? SOURCE[stream].what : orgs.label
  // One organization (or a few): its website, web news, LinkedIn and Facebook in one press. For the whole list the
  // posts stay a choice: reading every page uses more Apify credit.
  const [socialPick, setSocialPick] = useState<boolean | null>(null)
  const social = stream !== 'general' && mode === 'new' && (socialPick ?? !orgs.all)
  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  const start = useMutation({
    mutationFn: () => api.deskRefresh({ date_from: from, date_to: to, mode, stream, org_ids: orgs.ids, social }),
    onSuccess: (state) => {
      qc.setQueryData(['desk-refresh', stream], state)
      onStarted?.()
      if (mode === 'full') {
        // The days were cleared on the server already: show the emptied page now.
        for (const key of ['articles', 'article-counts', 'draft-jobs', 'desk', 'desk-social']) qc.invalidateQueries({ queryKey: [key] })
        const s = state.stats
        toast.success(`Cleared ${rangeText}`, {
          description: [
            `${plural(s.removed ?? 0, 'draft')} and ${plural(s.cleared ?? 0, 'news item')} deleted.`,
            s.social_kept ? `Social posts were kept: ${s.social_kept}` : null,
            'Reading the news again takes about a minute, then the new drafts appear under Being written.',
          ]
            .filter(Boolean)
            .join(' '),
        })
      } else {
        const kept = state.stats?.social_kept
        toast.success(`Looking for new stories from ${fromText}`, {
          description: [
            social && !kept ? 'Its website and web news first, then its LinkedIn and Facebook posts.' : null,
            social && kept ? `Posts aren't read: ${kept}` : null,
            'Reading takes a minute or two, then the drafts appear under Being written. You can keep working.',
          ]
            .filter(Boolean)
            .join(' '),
        })
      }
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
            <h2 id="refresh-title" className="display text-xl font-semibold leading-tight">
              {stream === 'general' ? 'Get news' : 'Refresh news'} for {rangeText}
            </h2>
            <p className="mt-1 text-sm text-muted">
              News counts for a day by its publish date (Eastern time). Items with no date are not written.
            </p>
          </div>
          <Button size="sm" variant="ghost" aria-label="Close" onClick={close} icon={<X className="size-4" />} tip={{ title: 'Close', description: 'Nothing is refreshed.', shortcut: 'Esc' }} />
        </div>
        <div className="mt-4">
          <OrgPicker stream={stream} compact />
          {!orgs.all && (
            <p className="mt-1.5 text-xs text-muted">
              Only {plural(orgs.ids.length, stream === 'general' ? 'website' : 'organization')}: {orgs.chosen.slice(0, 6).map((o) => o.name).join(', ')}
              {orgs.chosen.length > 6 ? ` and ${orgs.chosen.length - 6} more` : ''}. Others are left alone.
            </p>
          )}
        </div>
        <div className="mt-4 space-y-2" role="radiogroup" aria-label="How to refresh">
          {modes(stream, fromText).map((m) => (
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
        {stream !== 'general' && mode === 'new' && (
          <label className="mt-3 flex cursor-pointer items-start gap-2.5 rounded-xl border border-line-soft p-3 text-sm hover:border-line">
            <input type="checkbox" className="mt-0.5 accent-[var(--c-accent)]" checked={social} onChange={(e) => setSocialPick(e.target.checked)} />
            <span>
              <span className="block font-medium">Also read their LinkedIn and Facebook posts</span>
              <span className="mt-0.5 block text-xs text-muted">
                After the websites and web news, the same {orgs.all ? 'organizations’' : 'organization’s'} posts for these days (at most the last {SOCIAL_DAYS}) are read through Apify and written up; posts already read are skipped.
                {orgs.all ? ' For the whole list this uses more Apify credit.' : ''}
              </span>
            </span>
          </label>
        )}
        {mode === 'full' && (
          <p className="mt-3 flex gap-2 text-xs text-danger">
            <CircleAlert className="mt-px size-3.5 shrink-0" /> The page clears as soon as you press the button. Edits you made to drafts still in review for{' '}
            {rangeText} will be lost. Drafts being written right now, and ones not made from news (recordings, transcripts, Scoop Radar), are kept.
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
export function RefreshStatus({ stream = 'p24' }: { stream?: NewsStream }) {
  const qc = useQueryClient()
  const { data } = useRefreshStatus(stream)
  const [hidden, setHidden] = useState<string | null>(null)
  const prev = useRef<DeskRefresh['status'] | undefined>(undefined)
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    if (prev.current === 'running' && data?.status !== 'running') {
      for (const key of ['articles', 'article-counts', 'draft-jobs', 'desk', 'desk-social']) qc.invalidateQueries({ queryKey: [key] })
    }
    prev.current = data?.status
  }, [data?.status, qc])

  if (!data || hidden === data.started_at) return null
  const recent = data.status === 'running' || (data.finished_at && now - new Date(data.finished_at).getTime() < 30 * 60_000)
  if (!recent) return null
  const days = data.date_from === data.date_to ? dayText(data.date_from) : `${dayText(data.date_from)} – ${dayText(data.date_to)}`
  const s = data.stats
  const names = data.org_names ?? []
  const fromOrgs = names.length ? ` from ${names.length <= 2 ? names.join(' and ') : `${names.length} ${stream === 'general' ? 'websites' : 'organizations'}`}` : ''
  let text: string
  if (data.status === 'running')
    text =
      (data.mode === 'full' ? `Cleared ${days} (${plural(s.removed ?? 0, 'draft')}, ${plural(s.cleared ?? 0, 'news item')}). ` : '') +
      (data.step === 'scan'
        ? `Refreshing ${days}: reading ${names.length ? fromOrgs.slice(6) : stream === 'general' ? 'the General News websites' : SOURCE[stream].what} (${stream === 'medtech' ? 'a few minutes' : stream === 'general' ? 'a minute or two' : 'up to a minute'})…`
        : data.step === 'check'
          ? `Refreshing ${days}: choosing the stories that fit the General News brief…`
        : data.step === 'social'
          ? `Refreshing ${days}: reading the LinkedIn and Facebook posts${data.mode === 'full' ? ' again' : ''}…`
          : `Refreshing ${days}: starting the drafts…`)
  else if (data.status === 'failed') text = `The refresh of ${days} failed: ${data.error ?? 'unknown error'}`
  else {
    const parts = [
      s.cleared ? `${plural(s.cleared, 'news item')} cleared` : null,
      `${plural(s.new ?? 0, 'new item')} found`,
      s.posts !== undefined ? `${plural(s.posts, 'social post')} read${data.mode === 'full' ? ' again' : ''}` : null,
      s.social_error ? `social posts failed: ${s.social_error}` : null,
      s.social_kept ? `social posts ${data.mode === 'full' ? 'kept' : 'not read'} (${s.social_kept.replace(/\.$/, '')})` : null,
      s.removed ? `${plural(s.removed, 'draft')} deleted` : null,
      `${plural(s.writing ?? 0, 'draft')} being written${s.from_week ? ` (${s.from_week} from the week before)` : ''}`,
      s.off_topic ? `${s.off_topic} not business, startup or university news` : null,
      s.repeats ? `${plural(s.repeats, 'repeat')} of another story` : null,
      s.kept ? `${s.kept} already had a draft` : null,
      s.left ? `${s.left} more left: press ${stream === 'general' ? 'Get news' : 'Refresh news'} again for them` : null,
    ].filter(Boolean)
    const what = data.mode === 'full' ? 'Full refresh of' : stream === 'general' ? 'Get news for' : 'Refresh of'
    text = `${what} ${days}${fromOrgs} ${ago(data.finished_at!)}: ${parts.join(' · ')}.`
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
