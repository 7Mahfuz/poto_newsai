import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { api } from '../lib/api'
import {
  HEALTH_TIMEOUT_MS,
  IGNITED_DURATION_MS,
  PREVIEW_MIN_MS,
  PROBE_GRACE_MS,
  STALL_THRESHOLD_MS,
  isWakeupPreview,
  nextPollDelayMs,
} from './wakeup/wakeupModel'
import type { WakePhase } from './wakeup/wakeupModel'

// Lazy-loaded so warm visits (<500ms) never download Three.js.
const WakeupHyperdrive = lazy(() =>
  import('./wakeup/WakeupHyperdrive').then((m) => ({ default: m.WakeupHyperdrive })),
)

export function ServerWakeGate({ children }: { children: ReactNode }) {
  const [preview] = useState(() =>
    typeof window !== 'undefined' ? isWakeupPreview(window.location.search) : false,
  )
  const [phase, setPhase] = useState<WakePhase>(() => (preview ? 'waking' : 'probing'))
  const [elapsedMs, setElapsedMs] = useState(0)
  const [checkingNow, setCheckingNow] = useState(false)

  const startedAtRef = useRef(0)
  const apiReadyRef = useRef(false)
  const previewHoldDoneRef = useRef(!preview)
  const mountedRef = useRef(true)
  const phaseRef = useRef<WakePhase>(preview ? 'waking' : 'probing')

  const transitionTo = useCallback((next: WakePhase) => {
    phaseRef.current = next
    setPhase(next)
  }, [])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
    }
  }, [])

  const attemptCheck = useCallback(async (outerSignal?: AbortSignal): Promise<boolean> => {
    const controller = new AbortController()
    const onOuterAbort = () => controller.abort()
    outerSignal?.addEventListener('abort', onOuterAbort, { once: true })
    const timer = window.setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS)
    try {
      return await api.health(controller.signal)
    } finally {
      window.clearTimeout(timer)
      outerSignal?.removeEventListener('abort', onOuterAbort)
    }
  }, [])

  const tryFinish = useCallback(() => {
    if (!apiReadyRef.current || !previewHoldDoneRef.current) return
    const current = phaseRef.current
    if (current === 'probing') {
      transitionTo('ready')
      return
    }
    if (current === 'waking') {
      transitionTo('ignited')
    }
  }, [transitionTo])

  useEffect(() => {
    startedAtRef.current = Date.now()
    const controller = new AbortController()
    let pollTimer = 0
    let graceTimer = 0
    let previewTimer = 0

    if (!preview) {
      graceTimer = window.setTimeout(() => {
        if (!controller.signal.aborted && phaseRef.current === 'probing') {
          transitionTo('waking')
        }
      }, PROBE_GRACE_MS)
    } else {
      previewTimer = window.setTimeout(() => {
        previewHoldDoneRef.current = true
        tryFinish()
      }, PREVIEW_MIN_MS)
    }

    const poll = async () => {
      if (controller.signal.aborted || apiReadyRef.current) return
      const ok = await attemptCheck(controller.signal)
      if (controller.signal.aborted) return
      if (ok) {
        apiReadyRef.current = true
        tryFinish()
        return
      }
      const elapsed = Date.now() - startedAtRef.current
      pollTimer = window.setTimeout(poll, nextPollDelayMs(elapsed))
    }

    void poll()

    return () => {
      controller.abort()
      window.clearTimeout(pollTimer)
      window.clearTimeout(graceTimer)
      window.clearTimeout(previewTimer)
    }
  }, [attemptCheck, preview, transitionTo, tryFinish])

  useEffect(() => {
    if (phase !== 'waking') return
    const id = window.setInterval(() => {
      setElapsedMs(Date.now() - startedAtRef.current)
    }, 250)
    return () => window.clearInterval(id)
  }, [phase])

  useEffect(() => {
    if (phase !== 'ignited') return
    const id = window.setTimeout(() => {
      transitionTo('ready')
    }, IGNITED_DURATION_MS)
    return () => window.clearTimeout(id)
  }, [phase, transitionTo])

  const handleRetry = useCallback(async () => {
    if (checkingNow || apiReadyRef.current) return
    setCheckingNow(true)
    const ok = await attemptCheck()
    if (!mountedRef.current) return
    setCheckingNow(false)
    if (ok) {
      apiReadyRef.current = true
      tryFinish()
    }
  }, [attemptCheck, checkingNow, tryFinish])

  const handleSkipPreview = useCallback(() => {
    previewHoldDoneRef.current = true
    if (apiReadyRef.current) {
      transitionTo('ready')
    }
  }, [transitionTo])

  if (phase === 'ready') return <>{children}</>
  if (phase === 'probing') return <div className="fixed inset-0 bg-canvas" aria-busy="true" />

  return (
    <Suspense fallback={<ChunkLoadingFallback />}>
      <WakeupHyperdrive
        phase={phase}
        elapsedMs={elapsedMs}
        stalled={elapsedMs >= STALL_THRESHOLD_MS}
        checkingNow={checkingNow}
        preview={preview}
        onRetry={() => void handleRetry()}
        onSkipPreview={handleSkipPreview}
      />
    </Suspense>
  )
}

function ChunkLoadingFallback() {
  return (
    <div className="fixed inset-0 z-50 grid place-items-end justify-center bg-[#060913] p-5 text-[#f4f3ee] sm:p-8">
      <div className="w-full max-w-md rounded-2xl border border-[#7fb2e5]/25 bg-[#111623]/80 p-4 backdrop-blur-md sm:p-5">
        <div className="flex items-center gap-2.5">
          <span className="size-2.5 animate-pulse-dot rounded-full bg-[#7fb2e5]" />
          <span className="display text-lg font-semibold">Spooling hyperdrive…</span>
        </div>
      </div>
    </div>
  )
}
