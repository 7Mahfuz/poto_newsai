import { RefreshCw, Rocket } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Tip } from '../Tooltip'
import { createStarshipWorld } from './StarshipWorld'
import type { StarshipWorldHandle } from './StarshipWorld'
import { formatElapsed, getIgnitionStage } from './wakeupModel'
import type { WakePhase } from './wakeupModel'

export interface WakeupHyperdriveProps {
  phase: WakePhase
  elapsedMs: number
  stalled: boolean
  checkingNow: boolean
  preview: boolean
  onRetry: () => void
  onSkipPreview: () => void
}

function hasWebGLSupport(): boolean {
  try {
    const canvas = document.createElement('canvas')
    return Boolean(canvas.getContext('webgl2') || canvas.getContext('webgl'))
  } catch {
    return false
  }
}

export function WakeupHyperdrive({
  phase,
  elapsedMs,
  stalled,
  checkingNow,
  preview,
  onRetry,
  onSkipPreview,
}: WakeupHyperdriveProps) {
  const hostRef = useRef<HTMLDivElement | null>(null)
  const worldRef = useRef<StarshipWorldHandle | null>(null)
  const [webglFailed, setWebglFailed] = useState(() => !hasWebGLSupport())
  const [boostedOnce, setBoostedOnce] = useState(false)
  const stage = getIgnitionStage(elapsedMs, phase, stalled)

  useEffect(() => {
    if (webglFailed) return
    const container = hostRef.current
    if (!container) return

    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    try {
      const world = createStarshipWorld(container, {
        initialIntensity: 0.16,
        reducedMotion: media.matches,
      })
      worldRef.current = world

      const onMotionChange = () => world.setReducedMotion(media.matches)
      media.addEventListener('change', onMotionChange)
      return () => {
        media.removeEventListener('change', onMotionChange)
        world.dispose()
        worldRef.current = null
      }
    } catch {
      queueMicrotask(() => setWebglFailed(true))
      return undefined
    }
  }, [webglFailed])

  useEffect(() => {
    worldRef.current?.setIntensity(stage.intensity)
  }, [stage.intensity])

  const ignited = phase === 'ignited'

  useEffect(() => {
    worldRef.current?.setIgnited(ignited)
  }, [ignited])

  const handleBoost = () => {
    setBoostedOnce(true)
    worldRef.current?.stoke()
  }

  return (
    <div
      className={`fixed inset-0 z-50 overflow-hidden bg-[#060913] text-[#f4f3ee] transition-opacity duration-500 ${
        ignited ? 'opacity-0' : 'opacity-100'
      }`}
      role="status"
      aria-live="polite"
    >
      {/* Interactive 3D starship hyperdrive viewport */}
      <div
        ref={hostRef}
        onClick={handleBoost}
        className="absolute inset-0 cursor-pointer select-none"
        aria-label="Starship hyperdrive ignition"
      >
        {webglFailed && <HyperdriveFallback intensity={stage.intensity} />}
      </div>

      {/* Top editorial mark + preview/interaction hints */}
      <div className="pointer-events-none relative z-10 flex items-start justify-between p-5 sm:p-8">
        <div className="flex items-center gap-3">
          <div className="grid size-9 place-items-center rounded-lg bg-[#d97757] text-[#1f1e1d] shadow-[0_8px_24px_-6px_rgba(217,119,87,0.55)]">
            <span className="display text-xl font-extrabold leading-none">N</span>
          </div>
          <div className="leading-tight">
            <div className="display text-[17px] font-bold tracking-tight text-[#f4f3ee]">NewsAI</div>
            <div className="font-mono text-[10px] uppercase tracking-[0.18em] text-[#c2beb2]">Editor&apos;s desk</div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {!webglFailed && !boostedOnce && (
            <span className="hidden rounded-full border border-[#f4f3ee]/10 bg-[#141926]/65 px-3 py-1 font-mono text-[11px] text-[#c2beb2] backdrop-blur-sm min-[440px]:inline-flex">
              Click space to fire afterburners
            </span>
          )}
          {preview && (
            <Tip tip={{ title: 'Skip preview', description: 'Exit preview hold and enter the desk as soon as the API responds.' }}>
              <button
                type="button"
                onClick={onSkipPreview}
                className="pointer-events-auto inline-flex h-8 items-center rounded-lg border border-[#f4f3ee]/15 bg-[#141926]/80 px-3 font-mono text-[11px] text-[#f4f3ee] backdrop-blur-md transition-colors hover:border-[#7fb2e5]/65 hover:text-[#7fb2e5]"
              >
                Skip preview
              </button>
            </Tip>
          )}
        </div>
      </div>

      {/* Bottom status card */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 flex justify-center p-5 sm:p-8">
        <div className="w-full max-w-md rounded-2xl border border-[#7fb2e5]/25 bg-[#111623]/78 p-4 text-[#f4f3ee] shadow-2xl backdrop-blur-md sm:p-5">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <span
                className={`size-2.5 rounded-full ${
                  ignited ? 'bg-[#7bc29a]' : 'animate-pulse-dot bg-[#7fb2e5]'
                }`}
              />
              <h1 className="display text-lg font-semibold sm:text-xl">
                {ignited ? 'Hyperdrive engaged — jumping to desk' : 'Spooling hyperdrive…'}
              </h1>
            </div>
            <span className="font-mono text-xs tabular-nums text-[#c2beb2]">{formatElapsed(elapsedMs)}</span>
          </div>

          <div className="mt-2 flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.12em] text-[#c2beb2]">
            <Rocket className="size-3.5 shrink-0 text-[#7fb2e5]" />
            <span>{stage.label}</span>
          </div>

          {stalled && !ignited && (
            <div className="pointer-events-auto mt-3.5 flex flex-wrap items-center justify-between gap-3 border-t border-[#f4f3ee]/10 pt-3">
              <p className="text-xs leading-relaxed text-[#c2beb2]">
                Taking longer than usual — the server may still be booting or unreachable.
              </p>
              <Tip
                disabled={checkingNow}
                tip={{
                  title: 'Retry health check',
                  description: 'Ping the API health endpoint right away instead of waiting for the next poll.',
                  effect: 'hero',
                  disabledReason: 'Health check in progress…',
                }}
              >
                <button
                  type="button"
                  onClick={onRetry}
                  disabled={checkingNow}
                  className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-[#d97757] px-3 text-xs font-medium text-[#1f1e1d] transition-colors hover:bg-[#e48b6d] disabled:opacity-60"
                >
                  <RefreshCw className={`size-3.5 ${checkingNow ? 'animate-spin' : ''}`} />
                  {checkingNow ? 'Checking…' : 'Retry now'}
                </button>
              </Tip>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function HyperdriveFallback({ intensity }: { intensity: number }) {
  const glowScale = 0.75 + intensity * 0.6
  return (
    <div
      className="relative grid size-full place-items-center overflow-hidden"
      style={{
        background:
          'radial-gradient(circle at 50% 52%, rgba(127, 178, 229, 0.24), rgba(11, 16, 30, 0.96) 54%, #060913 100%)',
      }}
    >
      <div
        aria-hidden
        className="size-44 rounded-full blur-2xl transition-transform duration-700"
        style={{
          background: 'radial-gradient(circle, rgba(168, 224, 255, 0.8), rgba(217, 119, 87, 0.28), transparent 70%)',
          transform: `scale(${glowScale})`,
        }}
      />
      <Rocket className="absolute size-14 -rotate-45 text-[#7fb2e5]" />
    </div>
  )
}
