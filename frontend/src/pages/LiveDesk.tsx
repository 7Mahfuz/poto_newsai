import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowUpRight, ClipboardPaste, Copy, FilePenLine, Mic, MicOff, Newspaper, Pause, Play, Radio, RotateCcw, Send, Sparkles, Square, Star,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { SocialPackDialog } from '../components/SocialPack'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, Field, Input, PageHeader, Select, Skeleton, Textarea, Toggle } from '../components/ui'
import { useConfirm } from '../lib/confirm'
import { useDraftJobs } from '../lib/draftJobs'
import { ago, friendlyAiError, plural } from '../lib/format'
import * as rec from '../lib/liveRecorder'
import { MOMENT_STYLE, liveApi } from '../lib/newsroom'
import type { Moment, MomentKind } from '../lib/newsroom'
import type { Tone } from '../lib/types'
import { ws as wsApi } from '../lib/workspace'
import { Modal } from './workspace/shared'

const STORE_KEY = 'newsai.live'

function remember(wsId: number, itemId: number | null) {
  try {
    if (itemId) localStorage.setItem(STORE_KEY, JSON.stringify({ wsId, itemId }))
    else localStorage.removeItem(STORE_KEY)
  } catch {
    /* storage unavailable */
  }
}
function remembered(): { wsId: number; itemId: number } | null {
  try {
    return JSON.parse(localStorage.getItem(STORE_KEY) || 'null')
  } catch {
    return null
  }
}

const clock = (ms: number) => {
  const s = Math.floor(ms / 1000)
  return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

// ---- choosing the event ------------------------------------------------------------------------------------

function Setup() {
  const navigate = useNavigate()
  const list = useQuery({ queryKey: ['workspaces', 'live'], queryFn: () => wsApi.list() })
  const [eventTitle, setEventTitle] = useState('')
  const [org, setOrg] = useState('')
  const [place, setPlace] = useState('')
  const create = useMutation({
    mutationFn: () =>
      wsApi.create({
        title: eventTitle.trim(),
        event_title: eventTitle.trim(),
        organization: org.trim() || null,
        location: place.trim() || null,
        event_date: new Date().toLocaleDateString('en-CA'),
      }),
    onSuccess: (w) => navigate(`/live/${w.id}`),
    onError: (e: Error) => toast.error("The event wasn't created", { description: e.message }),
  })
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <Card className="p-6">
        <Eyebrow>New event</Eyebrow>
        <h2 className="display mt-1 text-2xl font-semibold">What are you covering?</h2>
        <p className="mt-1 text-sm text-muted">The event's name and host help the AI name speakers and spot what's new.</p>
        <form
          className="mt-5 space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            if (eventTitle.trim()) create.mutate()
          }}
        >
          <Field label="Event"><Input value={eventTitle} onChange={(e) => setEventTitle(e.target.value)} placeholder="TEDCO Entrepreneur Expo 2026" maxLength={300} autoFocus /></Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Host (optional)"><Input value={org} onChange={(e) => setOrg(e.target.value)} placeholder="TEDCO" maxLength={300} /></Field>
            <Field label="Where (optional)"><Input value={place} onChange={(e) => setPlace(e.target.value)} placeholder="Baltimore Convention Center" maxLength={300} /></Field>
          </div>
          <Button type="submit" variant="primary" icon={<Radio className="size-4" />} loading={create.isPending} disabled={!eventTitle.trim()} disabledReason="Name the event first">
            Open the live desk
          </Button>
        </form>
      </Card>
      <Card className="p-5">
        <Eyebrow>Or continue an event workspace</Eyebrow>
        {list.isLoading ? (
          <Skeleton className="mt-3 h-40" />
        ) : (list.data ?? []).length === 0 ? (
          <p className="mt-3 text-sm text-faint">No workspaces yet.</p>
        ) : (
          <ul className="mt-3 max-h-80 space-y-1 overflow-y-auto">
            {(list.data ?? []).slice(0, 20).map((w) => (
              <li key={w.id}>
                <Link to={`/live/${w.id}`} className="block rounded-lg px-3 py-2 hover:bg-panel-2">
                  <span className="block truncate text-sm font-medium">{w.event_title || w.title}</span>
                  <span className="block truncate text-xs text-faint">{[w.organization, w.event_date, `updated ${ago(w.updated_at)}`].filter(Boolean).join(' · ')}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  )
}

// ---- the live view -----------------------------------------------------------------------------------------

function Level() {
  const [v, setV] = useState(0)
  useEffect(() => {
    let raf = 0
    const loop = () => {
      setV(rec.level())
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [])
  return (
    <div className="flex h-6 items-end gap-0.5" aria-hidden>
      {Array.from({ length: 14 }, (_, i) => {
        const on = v * 14 > i
        return <span key={i} className={clsx('w-1 rounded-full transition-[height] duration-75', on ? (i > 10 ? 'bg-danger' : 'bg-success') : 'bg-line')} style={{ height: `${30 + (i / 14) * 70}%` }} />
      })}
    </div>
  )
}

function Timer() {
  const ms = rec.useLiveClock()
  return <span className="font-mono text-2xl tabular-nums">{clock(ms)}</span>
}

function MomentCard({ m, fresh, onStar }: { m: Moment; fresh: boolean; onStar: () => void }) {
  const style = MOMENT_STYLE[m.kind]
  return (
    <li className={clsx('rounded-xl border bg-panel p-3.5 transition-colors', fresh ? 'animate-moment-in border-accent/60' : 'border-line-soft', m.starred && 'bg-accent/5')}>
      <div className="flex items-center gap-2 text-xs">
        <span className="inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium text-white" style={{ background: style.color }}>{style.label}</span>
        <Tip tip={{ title: `Newsworthiness ${m.score}/5`, description: '5 could lead the story.' }}>
          <span className="cursor-help font-mono tracking-tight text-accent">{'●'.repeat(m.score)}<span className="text-line">{'●'.repeat(5 - m.score)}</span></span>
        </Tip>
        {m.time && <span className="font-mono text-faint">{m.time}</span>}
        {m.kind === 'quote' && m.check === 'exact' && <span className="text-success">word for word ✓</span>}
        <span className="flex-1" />
        {m.kind === 'quote' && (
          <button type="button" onClick={() => navigator.clipboard.writeText(`“${m.text}”${m.speaker ? ` — ${m.speaker}` : ''}`).then(() => toast.success('Quote copied'))} className="rounded p-1 text-faint hover:bg-panel-2 hover:text-ink" aria-label="Copy quote">
            <Copy className="size-3.5" />
          </button>
        )}
        <Tip tip={{ title: m.starred ? 'Starred: the story builds on it' : 'Star for the story', description: 'Starred moments are what the AI leads the article with.' }}>
          <button type="button" onClick={onStar} className={clsx('rounded p-1 hover:bg-panel-2', m.starred ? 'text-accent' : 'text-faint hover:text-ink')} aria-pressed={m.starred} aria-label="Star this moment">
            <Star className={clsx('size-4', m.starred && 'fill-current')} />
          </button>
        </Tip>
      </div>
      <p className={clsx('mt-2 text-sm leading-snug', m.kind === 'quote' && 'font-serif text-base italic')}>{m.kind === 'quote' ? `“${m.text}”` : m.text}</p>
      {(m.speaker || m.why) && (
        <p className="mt-1.5 text-xs text-muted">
          {m.speaker && <b className="font-medium text-ink">{m.speaker}</b>}
          {m.speaker && m.why && ' · '}
          {m.why}
        </p>
      )}
    </li>
  )
}

function PracticeDialog({ open, onClose, onRun }: { open: boolean; onClose: () => void; onRun: (chunks: string[]) => void }) {
  const [text, setText] = useState('')
  const chunks = text
    .split(/\n\s*\n/)
    .flatMap((p) => (p.length > 700 ? p.match(/[^.!?]+[.!?]+\s*/g)?.reduce<string[]>((acc, s) => {
      if (!acc.length || (acc[acc.length - 1] + s).length > 600) acc.push(s)
      else acc[acc.length - 1] += s
      return acc
    }, []) ?? [p] : [p]))
    .map((p) => p.trim())
    .filter(Boolean)
  return (
    <Modal open={open} onClose={onClose} title="Practice run with a transcript">
      <div className="space-y-3 p-5">
        <p className="text-sm text-muted">
          No microphone, or showing the desk to someone? Paste a transcript of a talk or panel. It is fed in a piece every few seconds, as
          if it were being said now, and the AI flags moments as they come.
        </p>
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={10} placeholder="Paste a transcript here" />
        <div className="flex items-center justify-between">
          <span className="text-xs text-faint">{chunks.length ? `${plural(chunks.length, 'piece')}, about ${Math.ceil((chunks.length * 6) / 60)} min` : ''}</span>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={onClose}>Cancel</Button>
            <Button variant="primary" icon={<Play className="size-4" />} disabled={!chunks.length} disabledReason="Paste a transcript first" onClick={() => onRun(chunks)}>Start the practice run</Button>
          </div>
        </div>
      </div>
    </Modal>
  )
}

function StoryPanel({ wsId, itemId, starred }: { wsId: number; itemId: number; starred: number }) {
  const qc = useQueryClient()
  const [tone, setTone] = useState<Tone>('neutral')
  const [note, setNote] = useState('')
  const [jobId, setJobId] = useState<number | null>(null)
  const [social, setSocial] = useState(false)
  const jobs = useDraftJobs()
  const job = jobs.data?.find((j) => j.id === jobId)
  const start = useMutation({
    mutationFn: () => liveApi.story(wsId, itemId, tone, note.trim() || null),
    onSuccess: (r) => {
      setJobId(r.job_id)
      qc.invalidateQueries({ queryKey: ['draft-jobs'] })
    },
    onError: (e: Error) => toast.error("Writing didn't start", { description: friendlyAiError(e.message) }),
  })
  if (job?.status === 'done' && job.article_id) {
    return (
      <Card className="border-success/40 p-5">
        <Eyebrow className="text-success">Story ready</Eyebrow>
        <h3 className="display mt-1 text-xl font-semibold leading-tight">{job.headline}</h3>
        <div className="mt-4 flex flex-wrap gap-2">
          <Link to={`/review/${job.article_id}`}><Button variant="primary" icon={<Newspaper className="size-4" />}>Open in Review</Button></Link>
          <Button icon={<Sparkles className="size-4" />} onClick={() => setSocial(true)}>Make the social pack</Button>
          <Link to={`/workspace/${wsId}`}><Button variant="ghost" icon={<ArrowUpRight className="size-4" />}>Open the workspace</Button></Link>
        </div>
        {social && <SocialPackDialog articleId={job.article_id} headline={job.headline ?? ''} open={social} onClose={() => setSocial(false)} />}
      </Card>
    )
  }
  if (job) {
    return (
      <Card className="p-5">
        <Eyebrow>{job.status === 'failed' ? 'Writing failed' : 'Writing the story'}</Eyebrow>
        {job.status === 'failed' ? (
          <>
            <p className="mt-2 text-sm text-danger">{job.error}</p>
            <Button className="mt-3" icon={<RotateCcw className="size-4" />} onClick={() => start.mutate()} loading={start.isPending}>Try again</Button>
          </>
        ) : (
          <>
            <p className="mt-2 text-sm text-muted">{job.step === 'writing' ? 'Writing the article…' : 'Reading the transcript…'} About a minute. You can leave this page; you'll get a message when it's ready.</p>
            <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full w-1/3 animate-sheen rounded-full bg-accent" /></div>
          </>
        )}
      </Card>
    )
  }
  return (
    <Card className="p-5">
      <Eyebrow>Write the story now</Eyebrow>
      <p className="mt-1 text-sm text-muted">
        {starred ? `The AI leads with your ${plural(starred, 'starred moment')}` : 'Star moments to tell the AI what to lead with'}, uses the full transcript and the workspace's
        material, and follows the house style. The draft goes to the Potomac24 News Review.
      </p>
      <div className="mt-3 grid gap-3 sm:grid-cols-[180px_minmax(0,1fr)]">
        <Select value={tone} onChange={(e) => setTone(e.target.value as Tone)} aria-label="Style">
          <option value="neutral">Neutral news story</option>
          <option value="brief">Brief (250–350 words)</option>
          <option value="explanatory">Explainer</option>
          <option value="detailed">Detailed (900–1,000 words)</option>
        </Select>
        <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to the writer (optional)" maxLength={800} />
      </div>
      <Button className="mt-3" variant="primary" icon={<FilePenLine className="size-4" />} loading={start.isPending} onClick={() => start.mutate()}>
        Write the story
      </Button>
    </Card>
  )
}

function Desk({ wsId }: { wsId: number }) {
  const confirm = useConfirm()
  const state = rec.useLive()
  const workspace = useQuery({ queryKey: ['workspace', wsId], queryFn: () => wsApi.get(wsId) })
  const [speakers, setSpeakers] = useState(false)
  const [note, setNote] = useState('')
  const [filter, setFilter] = useState<MomentKind | 'starred' | null>(null)
  const [practice, setPractice] = useState(false)
  const [practicing, setPracticing] = useState(false)
  const stopPractice = useRef(false)
  const transcriptRef = useRef<HTMLDivElement>(null)

  const live = state.wsId === wsId ? state.live : null
  const itemId = live?.item_id ?? null
  const ended = !!live && live.status !== 'transcribing'
  const recording = state.status === 'recording' || state.status === 'paused'

  // Carry on a recording this browser was making (after a reload).
  useEffect(() => {
    const r = remembered()
    if (state.wsId === wsId || !r || r.wsId !== wsId) return
    liveApi.state(wsId, r.itemId).then((s) => rec.attach(wsId, s)).catch(() => remember(wsId, null))
  }, [wsId, state.wsId])

  useEffect(() => {
    const el = transcriptRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [live?.text])

  const begin = useMutation({
    mutationFn: () => liveApi.start(wsId, { speakers }),
    onSuccess: async (s) => {
      rec.attach(wsId, s)
      remember(wsId, s.item_id)
      await rec.start(wsId, s.item_id)
    },
    onError: (e: Error) => toast.error("Couldn't go live", { description: e.message }),
  })
  const ensureItem = async () => {
    if (itemId) return itemId
    const s = await liveApi.start(wsId, { speakers })
    rec.attach(wsId, s)
    remember(wsId, s.item_id)
    return s.item_id
  }
  const addNote = useMutation({
    mutationFn: async (text: string) => liveApi.note(wsId, await ensureItem(), text, recording || rec.elapsedSeconds() ? rec.elapsedSeconds() : null),
    onSuccess: (s) => {
      rec.applyState(s)
      setNote('')
    },
    onError: (e: Error) => toast.error("The note wasn't added", { description: e.message }),
  })
  const end = useMutation({
    mutationFn: async () => {
      rec.stop()
      stopPractice.current = true
      // Let the last part finish sending before closing the transcript.
      for (let i = 0; i < 120 && rec.pending() > 0; i++) await new Promise((r) => setTimeout(r, 500))
      return liveApi.finish(wsId, itemId!)
    },
    onSuccess: (s) => {
      rec.applyState(s)
      toast.success('The event is wrapped up', { description: `${plural(s.words, 'word')} and ${plural(s.moments.length, 'moment')} saved in the workspace.` })
    },
    onError: (e: Error) => toast.error("Couldn't end the recording", { description: e.message }),
  })
  const star = useMutation({
    mutationFn: (m: Moment) => liveApi.star(wsId, itemId!, m.id, !m.starred),
    onSuccess: (m) => rec.patchMoment(m),
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })

  const runPractice = async (chunks: string[]) => {
    setPractice(false)
    setPracticing(true)
    stopPractice.current = false
    try {
      const id = await ensureItem()
      for (const c of chunks) {
        if (stopPractice.current) break
        // Added as transcript text (no "Note:" label), as if it had just been said.
        rec.applyState(await liveApi.note(wsId, id, c, null))
        await new Promise((r) => setTimeout(r, 5000))
      }
    } catch (e) {
      toast.error('The practice run stopped', { description: (e as Error).message })
    } finally {
      setPracticing(false)
    }
  }

  const moments = [...(live?.moments ?? [])].reverse()
  const shown = moments.filter((m) => (filter === 'starred' ? m.starred : filter ? m.kind === filter : true))
  const starred = moments.filter((m) => m.starred).length
  const failed = state.parts.find((p) => p.status === 'error')
  const sending = state.parts.filter((p) => p.status === 'waiting' || p.status === 'sending').length
  const ws = workspace.data

  return (
    <div>
      <PageHeader
        eyebrow="Live event desk"
        title={ws ? ws.event_title || ws.title : <Skeleton className="h-12 w-80" />}
        actions={<Link to={`/workspace/${wsId}`}><Button variant="ghost" icon={<ArrowUpRight className="size-4" />}>Workspace</Button></Link>}
      >
        {ws && [ws.organization, ws.location, ws.event_date].filter(Boolean).join(' · ')}
      </PageHeader>

      {/* Control bar */}
      <Card className={clsx('mb-5 flex flex-wrap items-center gap-4 p-4', state.status === 'recording' && 'border-danger/40')}>
        {recording ? (
          <>
            <span className="inline-flex items-center gap-2 rounded-full bg-danger px-3 py-1 text-sm font-bold tracking-wider text-white">
              <span className={clsx('size-2 rounded-full bg-white', state.status === 'recording' && 'animate-pulse')} /> {state.status === 'paused' ? 'PAUSED' : 'LIVE'}
            </span>
            <Timer />
            <Level />
            <span className="flex-1" />
            {state.status === 'recording' ? (
              <Button icon={<Pause className="size-4" />} onClick={rec.pause}>Pause</Button>
            ) : (
              <Button icon={<Play className="size-4" />} onClick={rec.resume}>Resume</Button>
            )}
          </>
        ) : ended ? (
          <>
            <span className="inline-flex items-center gap-2 rounded-full bg-panel-2 px-3 py-1 text-sm font-semibold text-muted">ENDED</span>
            <span className="text-sm text-muted">{plural(live!.words, 'word')} · {plural(live!.moments.length, 'moment')} · {starred} starred</span>
          </>
        ) : (
          <>
            <Button variant="primary" className="h-12 px-6 text-base" icon={<Mic className="size-5" />} loading={begin.isPending || state.status === 'starting'} onClick={() => begin.mutate()} disabled={practicing} disabledReason="A practice run is going">
              {itemId ? 'Resume recording' : 'Go live'}
            </Button>
            <label className="flex items-center gap-2 text-sm text-muted">
              <Toggle checked={speakers} onChange={setSpeakers} label="Tell voices apart" tip={{ title: 'Tell voices apart', description: 'Labels Speaker 1, Speaker 2… Slower, and only when the AI that does it is free.' }} /> Tell voices apart
            </label>
            <span className="flex-1" />
            <Button variant="ghost" icon={<ClipboardPaste className="size-4" />} onClick={() => setPractice(true)} disabled={practicing} disabledReason="A practice run is going" tip={{ title: 'Practice run', description: 'Paste a transcript and watch the desk work without a microphone.' }}>
              {practicing ? 'Practice run going…' : 'Practice run'}
            </Button>
          </>
        )}
        {(recording || (itemId && !ended)) && (
          <Button
            variant="danger"
            icon={<Square className="size-4" />}
            loading={end.isPending}
            onClick={async () => {
              if (await confirm({ title: 'End the event?', body: 'Recording stops, the last minute is sent, and the transcript is closed. You can then write the story.', confirmLabel: 'End event' })) end.mutate()
            }}
          >
            End event
          </Button>
        )}
      </Card>

      {state.micError && state.wsId === wsId && (
        <p className="mb-4 flex items-center gap-2 rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger"><MicOff className="size-4" /> {state.micError}</p>
      )}
      {failed && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-danger/30 bg-danger/10 px-4 py-3 text-sm text-danger">
          <span className="flex-1">Minute {failed.n} wasn't transcribed: {friendlyAiError(failed.error ?? '')} Everything is kept; later minutes wait for it.</span>
          <Button size="sm" icon={<RotateCcw className="size-3.5" />} onClick={rec.retry}>Retry</Button>
        </div>
      )}
      {state.momentsError && state.wsId === wsId && !failed && <p className="mb-4 text-xs text-faint">{state.momentsError}</p>}

      {ended && itemId && <div className="mb-5"><StoryPanel wsId={wsId} itemId={itemId} starred={starred} /></div>}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_420px]">
        <Card className="flex h-[620px] flex-col p-5">
          <div className="flex items-center justify-between">
            <Eyebrow>Transcript</Eyebrow>
            <span className="font-mono text-xs text-faint">
              {live ? plural(live.words, 'word') : ''}{sending ? ` · sending ${plural(sending, 'minute')}…` : ''}
            </span>
          </div>
          <div ref={transcriptRef} className="mt-3 min-h-0 flex-1 overflow-y-auto whitespace-pre-wrap rounded-xl bg-panel-2/40 p-4 text-[0.9375rem] leading-relaxed">
            {live?.text ? (
              live.text
            ) : (
              <span className="text-faint">
                {recording ? 'Listening… the first words appear about a minute after they are said.' : 'Press Go live when the event starts. Text appears a minute at a time, and the AI flags the moments worth reporting on the right.'}
              </span>
            )}
          </div>
          {!ended && (
            <form
              className="mt-3 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                if (note.trim()) addNote.mutate(note.trim())
              }}
            >
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Type a note (what you see, a name, a number)… Enter to add" maxLength={2000} />
              <Button type="submit" icon={<Send className="size-4" />} loading={addNote.isPending} disabled={!note.trim()} disabledReason="Type a note first">Add</Button>
            </form>
          )}
        </Card>

        <Card className="flex h-[620px] flex-col p-5">
          <div className="flex items-center justify-between">
            <Eyebrow className="flex items-center gap-1.5"><Sparkles className="size-3.5 text-accent" /> Moments · {moments.length}</Eyebrow>
            {starred > 0 && <span className="text-xs text-accent">★ {starred} starred</span>}
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {([null, 'starred', 'announcement', 'number', 'quote', 'decision', 'claim'] as const).map((k) => (
              <button
                key={k ?? 'all'}
                type="button"
                onClick={() => setFilter(k)}
                className={clsx('rounded-full border px-2.5 py-0.5 text-xs transition-colors', filter === k ? 'border-accent bg-accent text-on-accent' : 'border-line text-muted hover:border-faint')}
              >
                {k === null ? 'All' : k === 'starred' ? '★ Starred' : MOMENT_STYLE[k].label}
              </button>
            ))}
          </div>
          <ul className="mt-3 min-h-0 flex-1 space-y-2.5 overflow-y-auto pr-1">
            {shown.length === 0 ? (
              <li className="rounded-xl border border-dashed border-line p-6 text-center text-sm text-faint">
                {moments.length ? 'No moments of this kind yet.' : 'Announcements, numbers, quotes, decisions and claims to check show up here as they happen.'}
              </li>
            ) : (
              shown.map((m) => <MomentCard key={m.id} m={m} fresh={state.fresh.includes(m.id)} onStar={() => star.mutate(m)} />)
            )}
          </ul>
        </Card>
      </div>
      <PracticeDialog open={practice} onClose={() => setPractice(false)} onRun={runPractice} />
    </div>
  )
}

export function LiveDesk() {
  const { id } = useParams()
  const wsId = Number(id)
  if (!wsId) {
    return (
      <div>
        <PageHeader eyebrow="Newsroom · at the event" title={<span className="inline-flex items-center gap-3"><Radio className="size-9 text-danger" /> Live Event Desk</span>}>
          Record a talk or panel and watch the AI flag announcements, numbers and quotes as they're said. When it ends, the story is one click
          away, with the moments you starred as its lead.
        </PageHeader>
        <Setup />
      </div>
    )
  }
  return <Desk key={wsId} wsId={wsId} />
}
