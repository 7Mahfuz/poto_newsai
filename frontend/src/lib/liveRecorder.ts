/**
 * Live Event Desk recorder: the microphone cut into 45-second parts, each sent to the workspace as soon as it
 * ends, so the transcript and the AI's "moments" arrive while the event is still going.
 *
 * It lives outside React (like the Record page's recorder) so a recording survives opening another page.
 * Parts are sent one at a time, in order (the server checks the order). When a part fails (a rate limit, the
 * network), sending stops there and the editor presses Retry; nothing recorded is lost.
 */
import { useSyncExternalStore } from 'react'
import { toBase64 } from './files'
import { liveApi } from './newsroom'
import type { LiveState, Moment } from './newsroom'

export const LIVE_SEGMENT_SECONDS = 45
const BITRATE = 48_000

export type LiveStatus = 'idle' | 'starting' | 'recording' | 'paused'
export type LivePart = { n: number; blob: Blob; mime: string; seconds: number; offset: number; status: 'waiting' | 'sending' | 'done' | 'error'; error?: string }

type State = {
  status: LiveStatus
  wsId: number | null
  itemId: number | null
  parts: LivePart[]
  live: LiveState | null
  /** Moment ids that arrived in the last few seconds (the page highlights them). */
  fresh: string[]
  micError: string | null
  momentsError: string | null
}

let state: State = { status: 'idle', wsId: null, itemId: null, parts: [], live: null, fresh: [], micError: null, momentsError: null }
const listeners = new Set<() => void>()
let elapsedMs = 0
const clockListeners = new Set<() => void>()

function set(patch: Partial<State>) {
  state = { ...state, ...patch }
  listeners.forEach((l) => l())
}
const setClock = (ms: number) => {
  elapsedMs = ms
  clockListeners.forEach((l) => l())
}

export const useLive = () =>
  useSyncExternalStore(
    (l) => (listeners.add(l), () => listeners.delete(l)),
    () => state,
  )
export const useLiveClock = () =>
  useSyncExternalStore(
    (l) => (clockListeners.add(l), () => clockListeners.delete(l)),
    () => elapsedMs,
  )
export const elapsedSeconds = () => elapsedMs / 1000

/** Show a state the server returned (after a part, a typed note or a star). */
export function applyState(live: LiveState) {
  const fresh = live.new_moments.map((m) => m.id)
  set({ live, fresh: fresh.length ? fresh : state.fresh, momentsError: live.moments_error })
  if (fresh.length) window.setTimeout(() => set({ fresh: state.fresh.filter((id) => !fresh.includes(id)) }), 6000)
}

export function patchMoment(m: Moment) {
  if (!state.live) return
  set({ live: { ...state.live, moments: state.live.moments.map((x) => (x.id === m.id ? m : x)) } })
}

/** Attach the page to a recording (a new one, or one carried on after a reload). */
export function attach(wsId: number, live: LiveState) {
  if (state.status !== 'idle' && (state.wsId !== wsId || state.itemId !== live.item_id)) return
  set({ wsId, itemId: live.item_id, live })
}

export function detach() {
  if (state.status !== 'idle' || busy()) return
  set({ wsId: null, itemId: null, parts: [], live: null, fresh: [], momentsError: null })
  setClock(0)
}

// ---- microphone ------------------------------------------------------------------------------------------

let stream: MediaStream | null = null
let audioCtx: AudioContext | null = null
let analyser: AnalyserNode | null = null
let levelBuf: Uint8Array<ArrayBuffer> | null = null
let rec: MediaRecorder | null = null
let segMs = 0
let nextN = 1
let tick: number | null = null
let lastTick = 0

export function unsupported(): string | null {
  if (typeof window === 'undefined') return 'Recording runs in the browser.'
  if (!window.isSecureContext) return 'Browsers only allow the microphone on secure (https) pages.'
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') return "This browser can't record audio. Try a current Chrome, Edge, Firefox or Safari."
  return null
}

function pickMime() {
  return ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4'].find((t) => MediaRecorder.isTypeSupported?.(t)) ?? ''
}

export function level(): number {
  if (!analyser || !levelBuf || state.status !== 'recording') return 0
  analyser.getByteTimeDomainData(levelBuf)
  let peak = 0
  for (const v of levelBuf) peak = Math.max(peak, Math.abs(v - 128))
  return Math.min(1, peak / 90)
}

function startSegment() {
  if (!stream) return
  const mime = pickMime()
  const r = new MediaRecorder(stream, { ...(mime ? { mimeType: mime } : {}), audioBitsPerSecond: BITRATE })
  const chunks: Blob[] = []
  const n = nextN++
  const startMs = elapsedMs
  const offset = Math.round(startMs / 1000)
  segMs = 0
  r.ondataavailable = (e) => {
    if (e.data.size) chunks.push(e.data)
  }
  r.onstop = () => {
    const seconds = Math.round((elapsedMs - startMs) / 1000)
    if (!chunks.length) return
    const type = r.mimeType || mime || 'audio/webm'
    set({ parts: [...state.parts, { n, blob: new Blob(chunks, { type }), mime: type, seconds: Math.max(1, seconds), offset, status: 'waiting' }] })
    pump()
  }
  r.start(1000)
  rec = r
}

function onTick() {
  const now = performance.now()
  const dt = now - lastTick
  lastTick = now
  if (state.status !== 'recording' || !rec) return
  segMs += dt
  setClock(elapsedMs + dt)
  if (segMs >= LIVE_SEGMENT_SECONDS * 1000) {
    const old = rec
    startSegment() // the next part starts before this one stops, so no words fall between them
    old.stop()
  }
}

export async function start(wsId: number, itemId: number) {
  if (state.status !== 'idle') return
  const why = unsupported()
  if (why) return set({ micError: why })
  set({ status: 'starting', micError: null, wsId, itemId })
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } })
  } catch (e) {
    const name = (e as { name?: string })?.name
    return set({
      status: 'idle',
      micError:
        name === 'NotAllowedError' || name === 'SecurityError'
          ? 'Microphone access was blocked. Allow it from the icon in the address bar, then press Go live again. You can also type notes below.'
          : name === 'NotFoundError'
            ? 'No microphone was found. Plug one in, or type notes below instead.'
            : `The microphone couldn't start: ${(e as Error)?.message || 'unknown error'}.`,
    })
  }
  try {
    audioCtx = new AudioContext()
    analyser = audioCtx.createAnalyser()
    analyser.fftSize = 1024
    levelBuf = new Uint8Array(new ArrayBuffer(analyser.fftSize))
    audioCtx.createMediaStreamSource(stream).connect(analyser)
  } catch {
    analyser = null
  }
  // Carry on numbering after parts already sent (a recording resumed after a reload).
  nextN = Math.max(nextN, (state.live?.parts_done ?? 0) + 1, ...state.parts.map((p) => p.n + 1))
  startSegment()
  lastTick = performance.now()
  tick = window.setInterval(onTick, 250)
  set({ status: 'recording' })
  stream.getAudioTracks()[0]?.addEventListener('ended', () => {
    if (state.status !== 'idle') {
      stop()
      set({ micError: 'The microphone disconnected, so recording stopped. What was recorded is still being sent.' })
    }
  })
}

export function pause() {
  if (state.status !== 'recording' || !rec) return
  onTick()
  rec.pause()
  set({ status: 'paused' })
}

export function resume() {
  if (state.status !== 'paused' || !rec) return
  rec.resume()
  lastTick = performance.now()
  set({ status: 'recording' })
}

export function stop() {
  if (state.status === 'idle') return
  onTick()
  const r = rec
  rec = null
  if (r && r.state !== 'inactive') r.stop()
  if (tick !== null) window.clearInterval(tick)
  tick = null
  stream?.getTracks().forEach((t) => t.stop())
  stream = null
  audioCtx?.close().catch(() => {})
  audioCtx = null
  analyser = null
  set({ status: 'idle' })
}

// ---- sending parts ---------------------------------------------------------------------------------------

let pumping = false

function patchPart(n: number, patch: Partial<LivePart>) {
  set({ parts: state.parts.map((p) => (p.n === n ? { ...p, ...patch } : p)) })
}

async function pump() {
  if (pumping) return
  pumping = true
  try {
    while (true) {
      const next = state.parts.find((p) => p.status !== 'done')
      if (!next || next.status === 'error' || state.wsId === null || state.itemId === null) break
      patchPart(next.n, { status: 'sending', error: undefined })
      try {
        const live = await liveApi.part(state.wsId, state.itemId, {
          n: next.n, offset_seconds: next.offset, mime_type: next.mime, data_base64: await toBase64(next.blob),
        })
        patchPart(next.n, { status: 'done' })
        applyState(live)
      } catch (e) {
        const msg = (e as Error).message
        // The server already has this part (e.g. sent twice after a reload): move on.
        if (/Part \d+ comes next/.test(msg) && Number(msg.match(/Part (\d+) comes next/)?.[1]) > next.n) {
          patchPart(next.n, { status: 'done' })
          continue
        }
        patchPart(next.n, { status: 'error', error: msg })
        break
      }
    }
  } finally {
    pumping = false
  }
}

export function retry() {
  set({ parts: state.parts.map((p) => (p.status === 'error' ? { ...p, status: 'waiting', error: undefined } : p)) })
  pump()
}

export const busy = () => state.status !== 'idle' || state.parts.some((p) => p.status !== 'done')
export const pending = () => state.parts.filter((p) => p.status !== 'done').length

if (typeof window !== 'undefined') {
  window.addEventListener('beforeunload', (e) => {
    if (busy()) e.preventDefault() // leaving would lose audio not yet sent
  })
}
