/**
 * Long audio and video for the workspace, transcribed part by part.
 *
 * The browser does the heavy work: it reads only the sound of a recording (also from a multi-hour video),
 * turns it into small speech-quality audio (Opus, or WAV where the browser can't make Opus) and cuts it into
 * parts of a few minutes, one part at a time, so memory stays low. Each part is sent as soon as it is ready
 * and its text is saved on the server, so nothing is lost when the tab closes: choosing the same file again
 * carries on from the next part.
 *
 * Lives outside React (like the recorder), so uploads keep going when the editor opens another conversation.
 */
import { useSyncExternalStore } from 'react'
import { ApiError } from './api'
import { toBase64 } from './files'
import { PART_SECONDS, canSendWhole, fileKey, planParts } from './mediaPlan'
import type { PartPlan } from './mediaPlan'
import { ws } from './workspace'

export type JobStatus = 'preparing' | 'sending' | 'waiting' | 'paused' | 'error' | 'done' | 'stopped'

export type MediaJob = {
  key: string
  wsId: number
  file: File
  title: string
  speakers: boolean
  itemId: number | null
  status: JobStatus
  partsDone: number
  partsTotal: number
  duration: number | null
  message: string | null
}

let jobs: MediaJob[] = []
const listeners = new Set<() => void>()
let running = false
let onItemChange: ((wsId: number) => void) | null = null

function emit() {
  jobs = [...jobs]
  listeners.forEach((l) => l())
}
function patch(key: string, p: Partial<MediaJob>) {
  jobs = jobs.map((j) => (j.key === key ? { ...j, ...p } : j))
  listeners.forEach((l) => l())
}

export function subscribe(l: () => void) {
  listeners.add(l)
  return () => {
    listeners.delete(l)
  }
}

export function useMediaJobs(wsId: number | null): MediaJob[] {
  const all = useSyncExternalStore(subscribe, () => jobs)
  return wsId == null ? all : all.filter((j) => j.wsId === wsId)
}

/** The page tells the queue how to refresh a workspace when a part lands. */
export function setOnItemChange(fn: ((wsId: number) => void) | null) {
  onItemChange = fn
}

export function enqueue(wsId: number, files: File[], speakers: boolean) {
  for (const file of files) {
    const key = fileKey(wsId, file)
    const existing = jobs.find((j) => j.key === key)
    if (existing && !['done', 'stopped'].includes(existing.status)) continue
    jobs = [
      ...jobs.filter((j) => j.key !== key),
      { key, wsId, file, title: file.name, speakers, itemId: null, status: 'waiting', partsDone: 0, partsTotal: 0, duration: null, message: null },
    ]
  }
  emit()
  void run()
}

/** Carry on after a pause (free limit) or an error. */
export function resume(key: string) {
  patch(key, { status: 'waiting', message: null })
  void run()
}

/** Keep what was transcribed so far as a finished transcript. */
export async function stop(key: string) {
  const job = jobs.find((j) => j.key === key)
  if (!job) return
  patch(key, { status: 'stopped', message: null })
  if (job.itemId != null) {
    await ws.finishMedia(job.wsId, job.itemId, true)
    onItemChange?.(job.wsId)
  }
}

export function dismiss(key: string) {
  jobs = jobs.filter((j) => j.key !== key)
  emit()
}

async function run() {
  if (running) return
  running = true
  try {
    for (;;) {
      const job = jobs.find((j) => j.status === 'waiting')
      if (!job) break
      await process(job)
    }
  } finally {
    running = false
  }
}

type Cutter = { parts: PartPlan[]; duration: number | null; mime: string; cut: (p: PartPlan) => Promise<Blob>; close: () => void }

async function openCutter(file: File): Promise<Cutter> {
  if (canSendWhole(file)) {
    let duration: number | null = null
    try {
      duration = await mediaDuration(file)
    } catch {
      /* the duration is only for display */
    }
    return {
      parts: [{ n: 1, start: 0, end: duration ?? 0 }],
      duration,
      mime: file.type || 'audio/mpeg',
      cut: async () => file,
      close: () => {},
    }
  }
  if (typeof AudioDecoder === 'undefined')
    throw new Error('This browser can’t cut long recordings. Use Chrome or Edge on a computer, or send files under 19 MB.')
  const mb = await import('mediabunny')
  const input = new mb.Input({ source: new mb.BlobSource(file), formats: mb.ALL_FORMATS })
  const track = await input.getPrimaryAudioTrack()
  if (!track) {
    input.dispose()
    throw new Error('This file has no sound track to transcribe.')
  }
  const duration = await input.computeDuration()
  const opus = await mb.canEncodeAudio('opus', { numberOfChannels: 1, sampleRate: 48000, bitrate: 32000 })
  const parts = planParts(duration, opus ? PART_SECONDS.opus : PART_SECONDS.wav)
  return {
    parts,
    duration,
    mime: opus ? 'audio/ogg' : 'audio/wav',
    cut: async (p) => {
      const output = new mb.Output({ format: opus ? new mb.OggOutputFormat() : new mb.WavOutputFormat(), target: new mb.BufferTarget() })
      const conversion = await mb.Conversion.init({
        input,
        output,
        video: { discard: true },
        audio: opus
          ? { numberOfChannels: 1, sampleRate: 48000, codec: 'opus', bitrate: 32000 }
          : { numberOfChannels: 1, sampleRate: 16000, codec: 'pcm-s16' },
        trim: { start: p.start, end: p.end },
        showWarnings: false,
      })
      if (!conversion.isValid) throw new Error('The browser can’t read the sound in this file. Try converting it to MP3 or M4A first.')
      await conversion.execute()
      const buf = output.target.buffer
      if (!buf) throw new Error('The part came out empty.')
      return new Blob([buf], { type: opus ? 'audio/ogg' : 'audio/wav' })
    },
    close: () => input.dispose(),
  }
}

async function mediaDuration(file: File): Promise<number | null> {
  const url = URL.createObjectURL(file)
  try {
    return await new Promise<number | null>((resolve) => {
      const a = document.createElement('audio')
      a.preload = 'metadata'
      a.onloadedmetadata = () => resolve(Number.isFinite(a.duration) ? a.duration : null)
      a.onerror = () => resolve(null)
      a.src = url
    })
  } finally {
    URL.revokeObjectURL(url)
  }
}

const stopped = (key: string) => jobs.find((j) => j.key === key)?.status !== 'preparing' && jobs.find((j) => j.key === key)?.status !== 'sending'

async function process(job: MediaJob) {
  const key = job.key
  patch(key, { status: 'preparing', message: 'Reading the file…' })
  let cutter: Cutter | null = null
  try {
    cutter = await openCutter(job.file)
    const total = cutter.parts.length
    if (!total) throw new Error('The recording seems to be empty (no length).')
    const item = await ws.startMedia(job.wsId, {
      filename: job.file.name,
      size: job.file.size,
      parts_total: total,
      duration_seconds: cutter.duration ? Math.round(cutter.duration) : null,
      speakers: job.speakers,
    })
    const done = item.meta.parts_done ?? 0
    patch(key, { itemId: item.id, partsTotal: total, partsDone: done, duration: cutter.duration, message: done ? `Carrying on from part ${done + 1}` : null })
    onItemChange?.(job.wsId)
    for (const p of cutter.parts) {
      if (p.n <= done) continue
      if (stopped(key)) return
      patch(key, { status: 'preparing', message: `Cutting part ${p.n} of ${total}…` })
      const blob = await cutter.cut(p)
      if (stopped(key)) return
      patch(key, { status: 'sending', message: `Transcribing part ${p.n} of ${total}…` })
      await ws.sendPart(job.wsId, item.id, { n: p.n, offset_seconds: p.start, mime_type: cutter.mime, data_base64: await toBase64(blob) })
      if (stopped(key)) return
      patch(key, { partsDone: p.n })
      onItemChange?.(job.wsId)
    }
    patch(key, { status: 'done', message: null })
  } catch (e) {
    if (stopped(key)) return // the editor pressed Stop while this part was on its way
    const err = e as Error
    if (err instanceof ApiError && err.status === 429) patch(key, { status: 'paused', message: err.message })
    else if (err instanceof ApiError && err.status === 409 && /comes next/.test(err.message)) {
      // Another tab sent a part meanwhile: start over from what the server has.
      patch(key, { status: 'waiting', message: null })
    } else patch(key, { status: 'error', message: err.message || 'Something went wrong.' })
    onItemChange?.(job.wsId)
  } finally {
    cutter?.close()
  }
}
