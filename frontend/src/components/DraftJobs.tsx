import { useMutation, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, Clock, FilePenLine, Hourglass, LoaderCircle, Play, RotateCcw, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { isActive, isWaiting, isWriting, useDraftJobs } from '../lib/draftJobs'
import { plural } from '../lib/format'
import { streamOf } from '../lib/streams'
import type { DraftJob, NewsStream } from '../lib/types'
import { Tip } from './Tooltip'
import { Button, Card } from './ui'

/** Refresh everything a finished job changes. */
function useRefreshDrafts() {
  const qc = useQueryClient()
  return useCallback(() => {
    qc.invalidateQueries({ queryKey: ['articles'] })
    qc.invalidateQueries({ queryKey: ['article-counts'] })
    qc.invalidateQueries({ queryKey: ['dashboard'] })
  }, [qc])
}

/** Mounted once in the layout: tells the editor when a story finishes, whatever page they are on. */
export function DraftJobsWatcher() {
  const jobs = useDraftJobs()
  const navigate = useNavigate()
  const refresh = useRefreshDrafts()
  const seen = useRef<Map<number, DraftJob['status']> | null>(null)

  useEffect(() => {
    if (!jobs.data) return
    const before = seen.current
    seen.current = new Map(jobs.data.map((j) => [j.id, j.status]))
    if (!before) return // first load: only remember, don't announce old results
    let changed = false
    for (const j of jobs.data) {
      const was = before.get(j.id)
      if (!was || !['queued', 'running', 'waiting'].includes(was) || isActive(j)) continue
      changed = true
      if (j.status === 'done') {
        toast.success('A story is ready for review', {
          description: j.headline ?? j.title,
          duration: 10_000,
          action: j.article_id ? { label: 'Open', onClick: () => navigate(`/review/${j.article_id}`) } : undefined,
        })
      } else {
        toast.error("A story couldn't be written", {
          description: `${j.title.slice(0, 80)}: ${j.error ?? 'unknown error'}`,
          duration: 12_000,
          action: { label: 'Details', onClick: () => navigate(streamOf(j.stream).path) },
        })
      }
    }
    if (changed) refresh()
  }, [jobs.data, navigate, refresh])

  return null
}

/** Header indicator: visible on every page while stories are being written. */
export function WritingPill() {
  const jobs = useDraftJobs()
  const active = (jobs.data ?? []).filter(isWriting).length
  const waiting = (jobs.data ?? []).filter(isWaiting).length
  // The page that lists them (Potomac24 when they are from several lists).
  const shown = (jobs.data ?? []).filter(active ? isWriting : isWaiting)
  const to = streamOf(shown.every((j) => j.stream === shown[0]?.stream) ? shown[0]?.stream : 'p24').path
  if (!active && waiting) {
    return (
      <Tip
        tip={{
          title: `${plural(waiting, 'story', 'stories')} waiting for the AI`,
          description: 'The AI providers were busy (rate-limited). These start again by themselves once the AI is free. Click to see them.',
          tone: 'info',
        }}
      >
        <Link
          to={to}
          className="flex h-9 shrink-0 items-center gap-2 rounded-lg border border-line-soft bg-panel-2 px-3 text-sm text-muted transition-colors hover:text-ink"
        >
          <Hourglass className="size-4" />
          <span className="hidden sm:inline">{plural(waiting, 'story', 'stories')} waiting for AI</span>
          <span className="font-condensed text-xs sm:hidden">{waiting}</span>
        </Link>
      </Tip>
    )
  }
  if (!active) return null
  return (
    <Tip
      tip={{
        title: `Writing ${plural(active, 'story', 'stories')}`,
        description: 'Stories the AI is drafting in the background. Click to inspect live progress.',
        effect: 'ai',
        tone: 'info',
      }}
    >
      <Link
        to={to}
        className="flex h-9 shrink-0 items-center gap-2 rounded-lg border border-accent/30 bg-accent/10 px-3 text-sm text-accent transition-colors hover:bg-accent/15"
      >
        <LoaderCircle className="size-4 animate-spin" />
        <span className="hidden sm:inline">Writing {plural(active, 'story', 'stories')}</span>
        <span className="font-condensed text-xs sm:hidden">{active}</span>
      </Link>
    </Tip>
  )
}

/** "Being written" list at the top of a review page: only that page's stories. */
export function DraftJobsPanel({ stream }: { stream: NewsStream }) {
  const jobs = useDraftJobs()
  const refresh = useRefreshDrafts()
  const qc = useQueryClient()
  const list = (jobs.data ?? []).filter((j) => (j.stream ?? 'p24') === stream)
  const reload = () => qc.invalidateQueries({ queryKey: ['draft-jobs'] })

  const clear = useMutation({
    mutationFn: () => api.clearFinishedDraftJobs(stream),
    onSettled: reload,
    onError: (e: Error) => toast.error("The list wasn't cleared", { description: e.message }),
  })

  if (!list.length) return null
  const active = list.filter(isWriting).length
  const waiting = list.filter(isWaiting).length
  const finished = list.length - active - waiting
  const waitNote = waiting
    ? `${plural(waiting, 'story is', 'stories are')} waiting for the AI (it was rate-limited) and will start again by ${waiting === 1 ? 'itself' : 'themselves'} once the AI is free.`
    : ''

  return (
    <Card className="mb-8 overflow-hidden">
      <div className="flex flex-wrap items-center gap-3 border-b border-line-soft px-4 py-3 sm:px-5">
        <FilePenLine className="size-4 text-accent" />
        <div className="min-w-0 flex-1">
          <h2 className="block-heading">Being written</h2>
          <p className="text-xs text-faint">
            {active
              ? `The AI is working on ${plural(active, 'story', 'stories')}. You can leave this page; you'll get a message when each one is ready.${waitNote ? ` ${waitNote}` : ''}`
              : waitNote || 'Recent stories written from your picks and cards. Open one to review it.'}
          </p>
        </div>
        {finished > 0 && (
          <Button
            size="sm"
            variant="ghost"
            loading={clear.isPending}
            onClick={() => clear.mutate()}
            tip={{ title: 'Clear finished jobs', description: 'Hide completed and failed entries from this panel (the drafts themselves are kept).' }}
          >
            Clear finished
          </Button>
        )}
      </div>
      <ul className="divide-y divide-line-soft">
        {list.map((j) => <JobRow key={j.id} job={j} onChange={() => { reload(); refresh() }} />)}
      </ul>
    </Card>
  )
}

function JobRow({ job, onChange }: { job: DraftJob; onChange: () => void }) {
  const retry = useMutation({
    mutationFn: () => api.retryDraftJob(job.id),
    onSuccess: () => toast.success('Trying again', { description: job.title }),
    onError: (e: Error) => toast.error("It didn't restart", { description: e.message }),
    onSettled: onChange,
  })
  const startNow = useMutation({
    mutationFn: () => api.retryDraftJob(job.id),
    onSuccess: () => toast.success('Starting it now', { description: `${job.title.slice(0, 80)}. If the AI is still busy, it goes back to waiting.` }),
    onError: (e: Error) => toast.error("It didn't start", { description: e.message }),
    onSettled: onChange,
  })
  const dismiss = useMutation({
    mutationFn: () => api.dismissDraftJob(job.id),
    onError: (e: Error) => toast.error("It wasn't removed", { description: e.message }),
    onSettled: onChange,
  })
  const confirm = useConfirm()
  const remove = async () => {
    if (
      isWaiting(job) &&
      !(await confirm({
        title: 'Stop waiting for this story?',
        body: "It won't be written when the AI is free. You can still write it later from where you picked it.",
        confirmLabel: 'Stop and remove',
        cancelLabel: 'Keep waiting',
        tone: 'danger',
      }))
    )
      return
    dismiss.mutate()
  }

  const more = job.origin === 'workspace' ? ' (workspace)' : job.picked > 1 ? ` + ${plural(job.picked - 1, job.origin === 'cards' ? 'more card' : job.origin === 'signals' ? 'more record' : 'more article')}` : ''
  const icon =
    job.status === 'done' ? <CircleCheck className="size-5 text-success" />
    : job.status === 'failed' ? <CircleAlert className="size-5 text-danger" />
    : job.status === 'queued' ? <Clock className="size-5 text-faint" />
    : job.status === 'waiting' ? <Hourglass className="size-5 text-warning" />
    : <LoaderCircle className="size-5 animate-spin text-accent" />

  return (
    <li className={clsx('flex flex-wrap items-start gap-3 px-4 py-3 sm:px-5', job.status === 'failed' && 'bg-danger/[0.03]')}>
      <span className="mt-0.5 shrink-0">{icon}</span>
      <div className="min-w-0 flex-1 basis-60">
        {job.status === 'done' && job.headline ? (
          <>
            <p className="text-sm font-medium">{job.headline}</p>
            <p className="truncate text-xs text-faint">From: {job.title}{more}</p>
          </>
        ) : (
          <p className="text-sm"><span className="font-medium">{job.title}</span><span className="text-faint">{more}</span></p>
        )}
        <p className={clsx('mt-0.5 text-xs', job.status === 'failed' ? 'text-danger' : 'text-muted')}>
          <StatusLine job={job} />
        </p>
        {job.skipped && job.skipped.length > 0 && (
          <details className="mt-1 text-xs text-faint">
            <summary className="cursor-pointer">{plural(job.skipped.length, 'article')} couldn't be read and {job.skipped.length === 1 ? 'was' : 'were'} left out</summary>
            <ul className="mt-1 list-disc pl-5">{job.skipped.map((s) => <li key={s.url}>{s.title}: {s.reason}</li>)}</ul>
          </details>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        {job.status === 'done' && job.article_id && (
          <Tip tip={{ title: 'Review draft', description: 'Open the finished draft to edit, verify checks, and publish.' }}>
            <Link to={`/review/${job.article_id}`} className="inline-flex h-8 items-center rounded-lg bg-accent px-3 font-condensed text-sm font-semibold text-on-accent hover:bg-accent-hover">
              Review draft
            </Link>
          </Tip>
        )}
        {job.status === 'failed' && (
          <Button
            size="sm"
            icon={<RotateCcw className="size-3.5" />}
            loading={retry.isPending}
            tip={{ title: 'Retry writing', description: `Write this story again from the same ${job.origin === 'cards' ? 'cards' : job.origin === 'signals' ? 'public records' : job.origin === 'workspace' ? 'workspace material' : 'articles'}.`, effect: 'ai' }}
            onClick={() => retry.mutate()}
          >
            Try again
          </Button>
        )}
        {job.status === 'waiting' && (
          <Button
            size="sm"
            variant="ghost"
            icon={<Play className="size-3.5" />}
            loading={startNow.isPending}
            tip={{ title: 'Start now', description: "Don't wait for the timer: try writing it right away. If the AI is still busy, it goes back to waiting.", effect: 'ai' }}
            onClick={() => startNow.mutate()}
          >
            Start now
          </Button>
        )}
        {(!isActive(job) || isWaiting(job)) && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={isWaiting(job) ? 'Stop waiting and remove' : 'Remove from this list'}
            tip={isWaiting(job)
              ? { title: 'Stop waiting', description: "Remove it from the list; it won't be written when the AI is free." }
              : { title: 'Remove from list', description: 'Dismiss this job entry from the status panel.' }}
            loading={dismiss.isPending}
            onClick={remove}
            icon={<X className="size-4" />}
          />
        )}
      </div>
    </li>
  )
}

function StatusLine({ job }: { job: DraftJob }) {
  const noun = job.origin === 'desk' ? (job.stream === 'medtech' ? 'MedTech list item' : job.stream === 'general' ? 'General News item' : 'Potomac24 list item') : job.origin === 'cards' ? 'Funding / Pitch card' : job.origin === 'signals' ? 'public record' : job.origin === 'workspace' ? 'part of material' : 'article'
  if (job.status === 'queued') return <>Waiting its turn (two stories are written at a time) · <Since iso={job.created_at} /></>
  if (job.status === 'running')
    return job.step === 'writing'
      ? <>AI is writing from {plural(job.used, noun)}… · <Since iso={job.started_at ?? job.created_at} /></>
      : <>Reading {job.origin === 'workspace' ? plural(job.used, 'part of material', 'parts of material') : `${plural(job.picked, 'article')} in full`}… · <Since iso={job.started_at ?? job.created_at} /></>
  if (job.status === 'waiting') return <WaitingLine job={job} />
  if (job.status === 'failed') return <>{job.error ?? "It couldn't be written."}</>
  return <>Ready · written from {plural(job.used, noun, job.origin === 'workspace' ? 'parts of material' : undefined)} in {took(job)}</>
}

function took(job: DraftJob): string {
  const start = new Date(job.started_at ?? job.created_at).getTime()
  const end = job.finished_at ? new Date(job.finished_at).getTime() : Date.now()
  const s = Math.max(0, Math.round((end - start) / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}

/** "Waiting for the AI … starts again in 3m 10s": counts down to retry_at, then says what it waits for. */
function WaitingLine({ job }: { job: DraftJob }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const left = job.retry_at ? Math.round((new Date(job.retry_at).getTime() - now) / 1000) : 0
  const tries = job.ai_waits > 1 ? ` (it has waited ${job.ai_waits} times; the gaps grow)` : ''
  return (
    <>
      The AI was busy (rate-limited), so this story is waiting{tries}.{' '}
      {left > 0
        ? <>It starts again by itself in {left < 60 ? `${left}s` : `${Math.floor(left / 60)}m ${left % 60}s`}, once the other stories are done.</>
        : <>It starts again by itself as soon as the other stories are done and the AI is free.</>}
    </>
  )
}

/** Live "1m 12s" counter. */
function Since({ iso }: { iso: string }) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000))
  return <>{s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`}</>
}
