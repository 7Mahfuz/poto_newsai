/**
 * Microphone recorder for the Record & transcribe page.
 *
 * It lives outside React so a recording keeps going (and keeps being transcribed) while the editor
 * opens another page. Long recordings are cut into parts of SEGMENT_SECONDS: each part is a complete
 * audio file that is sent for transcription as soon as it ends, so text appears while the meeting is
 * still being recorded and no upload is ever too large. Parts are transcribed one at a time, in order;
 * finished text waits in `inbox` until the page appends it to the transcript.
 */
import { useSyncExternalStore } from 'react'
import { api } from './api'
import type { AppliedCorrection, RecordingOrigin } from './types'

export const SEGMENT_SECONDS = 5 * 60
export const MAX_UPLOAD_MB = 19 // keep in step with backend/app/services/llm/speech.py MAX_AUDIO_BYTES
const BITRATE = 48_000 // speech-quality Opus: about 1.8 MB per 5-minute part

export type RecorderStatus = 'idle' | 'starting' | 'recording' | 'paused'
export type PartStatus = 'waiting' | 'transcribing' | 'done' | 'error' | 'skipped'

export type Part = {
  n: number
  label: string
  origin: RecordingOrigin
  blob: Blob
  url: string
  seconds: number | null
  status: PartStatus
  error?: string
  words?: number
}

export type InboxItem = { n: number; text: string; seconds: number | null; origin: RecordingOrigin; corrections: AppliedCorrection[] }

type State = {
  status: RecorderStatus
  parts: Part[]
  inbox: InboxItem[]
  micError: string | null
}

let state: State = { status: 'idle', parts: [], inbox: [], micError: null }
let elapsedMs = 0
const listeners = new Set<() => void>()
const clockListeners = new Set<() => void>()

function set(patch: Partial<State>) {
  state = { ...state, ...patch }
  listeners.forEach((l) => l())
}
function setClock(ms: number) {
  elapsedMs = ms
  clockListeners.forEach((l) => l())
}
const patchPart = (n: number, patch: Partial<Part>) => set({ parts: state.parts.map((p) => (p.n === n ? { ...p, ...patch } : p)) })

export function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export const useRecorder = () => useSyncExternalStore(subscribe, () => state)

/** Elapsed recording time, kept apart so only the timer re-renders four times a second. */
export const useRecorderClock = () =>
  useSyncExternalStore(
    (l) => (clockListeners.add(l), () => clockListeners.delete(l)),
    () => elapsedMs,
  )

// ---- support checks --------------------------------------------------------------------------------------

/** Why this browser can't record, or null when it can. */
export function recordingUnsupported(): string | null {
  if (typeof window === 'undefined') return 'Recording runs in the browser.'
  if (!window.isSecureContext) return 'Browsers only allow the microphone on secure (https) pages.'
  if (!navigator.mediaDevices?.getUserMedia) return "This browser can't use the microphone. Try a current Chrome, Edge, Firefox or Safari."
  if (typeof MediaRecorder === 'undefined') return "This browser can't record audio. Try a current Chrome, Edge, Firefox or Safari."
  return null
}

function pickMime(): string {
  const options = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']
  return options.find((t) => MediaRecorder.isTypeSupported?.(t)) ?? ''
}

function extFor(mime: string) {
  if (mime.includes('ogg')) return 'ogg'
  if (mime.includes('mp4')) return 'm4a'
  if (mime.includes('mpeg')) return 'mp3'
  if (mime.includes('wav')) return 'wav'
  return 'webm'
}

function micMessage(e: unknown): string {
  const name = (e as { name?: string })?.name
  if (name === 'NotAllowedError' || name === 'SecurityError')
    return 'Microphone access was blocked. Allow it from the icon in the address bar, then press Record again.'
  if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'No microphone was found. Plug one in or choose one in your system settings.'
  if (name === 'NotReadableError') return 'The microphone is busy in another app (a call, perhaps). Close it and try again.'
  return `The microphone couldn't start: ${(e as Error)?.message || 'unknown error'}.`
}

// ---- live recording ----------------------------------------------------------------------------------------

type Segment = { rec: MediaRecorder; n: number; ms: number }

let stream: MediaStream | null = null
let audioCtx: AudioContext | null = null
let analyser: AnalyserNode | null = null
let levelBuf: Uint8Array<ArrayBuffer> | null = null
let segment: Segment | null = null
let mime = ''
let tick: number | null = null
let lastTick = 0
let nextN = 1
let language: string | null = null

/** Current input loudness, 0–1, for the level meter. */
export function level(): number {
  if (!analyser || !levelBuf || state.status !== 'recording') return 0
  analyser.getByteTimeDomainData(levelBuf)
  let peak = 0
  for (const v of levelBuf) peak = Math.max(peak, Math.abs(v - 128))
  return Math.min(1, peak / 90)
}

export function setLanguage(lang: string | null) {
  language = lang
}

function startSegment() {
  if (!stream) return
  const rec = new MediaRecorder(stream, { ...(mime ? { mimeType: mime } : {}), audioBitsPerSecond: BITRATE })
  const seg: Segment = { rec, n: nextN++, ms: 0 }
  const chunks: Blob[] = []
  rec.ondataavailable = (e) => {
    if (e.data.size) chunks.push(e.data)
  }
  rec.onstop = () => {
    const seconds = Math.round(seg.ms / 1000)
    if (seconds < 1 || !chunks.length) return // a stray fraction of a second: nothing worth sending
    const type = rec.mimeType || mime || 'audio/webm'
    addPart(new Blob(chunks, { type }), { n: seg.n, seconds, origin: 'recording', label: `Part ${seg.n}` })
  }
  rec.start(1000)
  segment = seg
}

function onTick() {
  const now = performance.now()
  const dt = now - lastTick
  lastTick = now
  if (state.status !== 'recording' || !segment) return
  segment.ms += dt
  setClock(elapsedMs + dt)
  if (segment.ms >= SEGMENT_SECONDS * 1000) {
    // Start the next part before stopping this one, so no words fall between them.
    const old = segment
    startSegment()
    old.rec.stop()
  }
}

export async function start() {
  if (state.status !== 'idle') return
  const why = recordingUnsupported()
  if (why) return set({ micError: why })
  set({ status: 'starting', micError: null })
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  } catch (e) {
    return set({ status: 'idle', micError: micMessage(e) })
  }
  try {
    audioCtx = new AudioContext()
    analyser = audioCtx.createAnalyser()
    analyser.fftSize = 1024
    levelBuf = new Uint8Array(new ArrayBuffer(analyser.fftSize))
    audioCtx.createMediaStreamSource(stream).connect(analyser)
  } catch {
    analyser = null // the level meter is a nicety; recording works without it
  }
  mime = pickMime()
  setClock(0)
  try {
    startSegment()
  } catch (e) {
    release()
    return set({ status: 'idle', micError: `Recording couldn't start: ${(e as Error).message}` })
  }
  lastTick = performance.now()
  tick = window.setInterval(onTick, 250)
  set({ status: 'recording' })
  // The browser can end the stream on its own (mic unplugged, permission revoked): keep what was recorded.
  stream.getAudioTracks()[0]?.addEventListener('ended', () => {
    if (state.status !== 'idle') {
      stop()
      set({ micError: 'The microphone disconnected, so the recording stopped. What was recorded is being transcribed.' })
    }
  })
}

export function pause() {
  if (state.status !== 'recording' || !segment) return
  onTick()
  segment.rec.pause()
  set({ status: 'paused' })
}

export function resume() {
  if (state.status !== 'paused' || !segment) return
  segment.rec.resume()
  lastTick = performance.now()
  set({ status: 'recording' })
}

function release() {
  if (tick !== null) window.clearInterval(tick)
  tick = null
  stream?.getTracks().forEach((t) => t.stop())
  stream = null
  audioCtx?.close().catch(() => {})
  audioCtx = null
  analyser = null
}

export function stop() {
  if (state.status === 'idle') return
  onTick()
  const seg = segment
  segment = null
  if (seg && seg.rec.state !== 'inactive') seg.rec.stop()
  release()
  set({ status: 'idle' })
}

// ---- audio files -------------------------------------------------------------------------------------------

function audioDuration(url: string): Promise<number | null> {
  return new Promise((resolve) => {
    const a = new Audio()
    const done = (v: number | null) => {
      a.src = ''
      resolve(v)
    }
    a.preload = 'metadata'
    a.onloadedmetadata = () => done(Number.isFinite(a.duration) ? Math.round(a.duration) : null)
    a.onerror = () => done(null)
    window.setTimeout(() => done(null), 4000)
    a.src = url
  })
}

/** Queue an audio file for transcription. Returns an error message instead of queueing a bad file. */
export async function addFile(file: File): Promise<string | null> {
  const looksAudio = file.type.startsWith('audio/') || file.type === 'video/webm' || /\.(mp3|m4a|wav|webm|ogg|oga|opus|flac|aac|mp4|mpeg|mpga)$/i.test(file.name)
  if (!looksAudio) return 'Choose an audio recording: MP3, M4A, WAV, WebM, OGG or FLAC.'
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024)
    return `${file.name} is ${(file.size / 1024 / 1024).toFixed(0)} MB; files can be up to ${MAX_UPLOAD_MB} MB. Export it at a lower quality (mono, 64 kbps is plenty for speech) or split it.`
  const n = nextN++
  const part = addPart(file, { n, seconds: null, origin: 'upload', label: file.name })
  const seconds = await audioDuration(part.url)
  if (seconds !== null) patchPart(n, { seconds })
  return null
}

// ---- transcription queue -----------------------------------------------------------------------------------

function addPart(blob: Blob, meta: { n: number; seconds: number | null; origin: RecordingOrigin; label: string }): Part {
  const part: Part = { ...meta, blob, url: URL.createObjectURL(blob), status: 'waiting' }
  set({ parts: [...state.parts, part].sort((a, b) => a.n - b.n) })
  void pump()
  return part
}

const toDataUrl = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result))
    r.onerror = () => reject(new Error('The audio could not be read.'))
    r.readAsDataURL(blob)
  })

let pumping = false

/** Transcribe the earliest unfinished part. A failed part holds the queue so the text stays in order. */
async function pump() {
  if (pumping) return
  const next = state.parts.find((p) => p.status !== 'done' && p.status !== 'skipped')
  if (!next || next.status !== 'waiting') return
  pumping = true
  patchPart(next.n, { status: 'transcribing', error: undefined })
  try {
    const type = next.blob.type || 'audio/webm'
    const filename = next.origin === 'upload' ? next.label : `part-${next.n}.${extFor(type)}`
    const res = await api.transcribeAudio({ filename, mime_type: type, data_base64: await toDataUrl(next.blob), language })
    const text = res.text.trim()
    patchPart(next.n, { status: 'done', words: text ? text.split(/\s+/).length : 0 })
    if (text) set({ inbox: [...state.inbox, { n: next.n, text, seconds: next.seconds, origin: next.origin, corrections: res.corrections }] })
  } catch (e) {
    patchPart(next.n, { status: 'error', error: (e as Error).message })
  } finally {
    pumping = false
  }
  void pump()
}

export function retryPart(n: number) {
  patchPart(n, { status: 'waiting', error: undefined })
  void pump()
}

/** Give up on a part so the ones after it can go ahead. Its audio stays available to download. */
export function skipPart(n: number) {
  patchPart(n, { status: 'skipped' })
  void pump()
}

/** Hand finished text to the page (each item exactly once). */
export function takeInbox(): InboxItem[] {
  const items = state.inbox
  if (items.length) set({ inbox: [] })
  return items
}

export function busy() {
  return state.status !== 'idle' || state.parts.some((p) => p.status === 'waiting' || p.status === 'transcribing')
}

/** Forget finished parts (and free their audio) when a new transcript starts. */
export function clearParts() {
  if (busy()) return
  state.parts.forEach((p) => URL.revokeObjectURL(p.url))
  set({ parts: [], micError: null })
  setClock(0)
  nextN = 1
}

export const dismissMicError = () => set({ micError: null })

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', (e) => {
    if (busy()) e.preventDefault() // leaving would lose the recording and parts not yet transcribed
  })
}
