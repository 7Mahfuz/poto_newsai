import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { Check, RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { WIRE_SOURCES } from '../../lib/wire'
import { BrandLogo } from '../BrandLogo'
import { Tip } from '../Tooltip'
import { PRESS_STEPS, formatElapsed, getPressStage } from './wakeupModel'
import type { PressStage, WakePhase } from './wakeupModel'

export interface WakeupPressProps {
  phase: WakePhase
  elapsedMs: number
  stalled: boolean
  checkingNow: boolean
  preview: boolean
  onRetry: () => void
  onSkipPreview: () => void
}

/** A fresh "edition" is typeset every cycle, so the page keeps moving however long Render takes. */
const EDITION_MS = 7_000
const WIRE_TICK_MS = 1_500
const WIRE_VISIBLE = 5
const EASE_INK = [0.22, 1, 0.36, 1] as const

/** Deterministic line widths (%) per edition, so each one sets a little differently. */
function lineWidths(seed: number, count: number, min: number, max: number): number[] {
  const out: number[] = []
  let s = (seed * 7919 + 104729) % 233280
  for (let i = 0; i < count; i++) {
    s = (s * 9301 + 49297) % 233280
    out.push(Math.round(min + (s / 233280) * (max - min)))
  }
  return out
}

/**
 * Cold-start screen: while the Render API wakes, a Potomac24 front page is typeset — headlines ink
 * in, the wire pulls sources — and when the API answers a press roller sweeps the page and the desk opens.
 */
export function WakeupPress({
  phase,
  elapsedMs,
  stalled,
  checkingNow,
  preview,
  onRetry,
  onSkipPreview,
}: WakeupPressProps) {
  const stage = getPressStage(elapsedMs, phase, stalled)
  const printed = phase === 'ignited'
  const [edition, setEdition] = useState(0)
  const [wireTick, setWireTick] = useState(0)

  useEffect(() => {
    if (printed) return
    const editionTimer = window.setInterval(() => setEdition((e) => e + 1), EDITION_MS)
    const wireTimer = window.setInterval(() => setWireTick((t) => t + 1), WIRE_TICK_MS)
    return () => {
      window.clearInterval(editionTimer)
      window.clearInterval(wireTimer)
    }
  }, [printed])

  const [dateline] = useState(() =>
    new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }),
  )

  return (
    <MotionConfig reducedMotion="user">
      <div
        className={`fixed inset-0 z-50 overflow-y-auto bg-canvas text-ink transition-opacity duration-300 ${
          printed ? 'opacity-0 delay-700' : 'opacity-100'
        }`}
      >
        {preview && (
          <div className="absolute right-4 top-4 z-10 sm:right-6 sm:top-6">
            <Tip tip={{ title: 'Skip preview', description: 'Exit preview hold and enter the desk as soon as the API responds.' }}>
              <button
                type="button"
                onClick={onSkipPreview}
                className="inline-flex h-8 items-center rounded-lg border border-line bg-panel/85 px-3 font-condensed text-xs text-muted backdrop-blur transition-colors hover:border-p24-navy hover:text-ink"
              >
                Skip preview
              </button>
            </Tip>
          </div>
        )}

        <div className="mx-auto flex min-h-full w-full max-w-[600px] flex-col justify-center gap-5 px-4 py-10 sm:py-14">
          {/* The front page being set. Decorative: status is announced by the panel below. */}
          <motion.div
            aria-hidden
            initial={{ opacity: 0, y: 14 }}
            animate={printed ? { opacity: 1, y: -4, scale: 1.01 } : { opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: 0.5, ease: EASE_INK }}
            className="relative overflow-hidden rounded-2xl border border-line-soft bg-proof p-5 shadow-[0_28px_60px_-34px_rgb(31_30_29/0.45)] sm:p-7"
          >
            <div className="flex justify-center">
              <BrandLogo decorative className="h-10 sm:h-14" />
            </div>

            <div className="mt-4 flex items-center justify-between gap-3 border-y-[3px] border-double border-ink/60 py-1.5 font-condensed text-[0.6875rem] uppercase tracking-wide text-muted">
              <span className="truncate">{dateline}</span>
              <span className="hidden shrink-0 sm:inline">NewsAI · Editor&apos;s desk</span>
            </div>

            <div className="mt-5 grid grid-cols-1 gap-5 sm:grid-cols-[1.55fr_1fr]">
              <AnimatePresence mode="wait" initial={false}>
                <LeadStory key={edition} seed={edition} />
              </AnimatePresence>
              <WireColumn tick={wireTick} printed={printed} />
            </div>

            <AnimatePresence>{printed && <PressRoller />}</AnimatePresence>
          </motion.div>

          <StatusPanel
            stage={stage}
            printed={printed}
            stalled={stalled}
            elapsedMs={elapsedMs}
            checkingNow={checkingNow}
            onRetry={onRetry}
          />
        </div>
      </div>
    </MotionConfig>
  )
}

function InkBar({ width, delay, className }: { width: number; delay: number; className: string }) {
  return (
    <motion.div
      className={`origin-left rounded-full ${className}`}
      style={{ width: `${width}%` }}
      initial={{ scaleX: 0, opacity: 0.3 }}
      animate={{ scaleX: 1, opacity: 1 }}
      transition={{ delay, duration: 0.7, ease: EASE_INK }}
    />
  )
}

function LeadStory({ seed }: { seed: number }) {
  const head = lineWidths(seed + 1, 2, 62, 100)
  const deck = lineWidths(seed + 3, 1, 45, 80)
  const body = lineWidths(seed + 7, 6, 55, 100)
  return (
    <motion.div exit={{ opacity: 0, transition: { duration: 0.35 } }}>
      <div className="mb-2.5 font-condensed text-[0.6875rem] uppercase tracking-wide text-p24-red">Lead story</div>
      <div className="space-y-2">
        {head.map((w, i) => (
          <InkBar key={i} width={i === 0 ? 100 : w} delay={0.1 + i * 0.35} className="h-3.5 bg-ink/85 sm:h-4" />
        ))}
        <InkBar width={deck[0]} delay={0.85} className="h-2 bg-ink/35" />
      </div>

      <motion.div
        className="relative mt-4 aspect-[16/9] overflow-hidden rounded-md bg-panel-2"
        style={{
          backgroundImage:
            'radial-gradient(color-mix(in srgb, var(--c-p24-navy) 22%, transparent) 1px, transparent 1.5px)',
          backgroundSize: '7px 7px',
        }}
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 1, duration: 0.6 }}
      >
        <div className="absolute inset-0 animate-sheen bg-gradient-to-r from-transparent via-white/45 to-transparent dark:via-white/10" />
      </motion.div>

      <div className="mt-4 space-y-1.5">
        {body.map((w, i) => (
          <InkBar key={i} width={w} delay={1.5 + i * 0.26} className="h-1.5 bg-ink/25" />
        ))}
      </div>
    </motion.div>
  )
}

function WireColumn({ tick, printed }: { tick: number; printed: boolean }) {
  const items = Array.from({ length: Math.min(WIRE_VISIBLE, tick + 1) }, (_, i) => {
    const n = tick - i
    return { n, name: WIRE_SOURCES[n % WIRE_SOURCES.length], pulling: i === 0 && !printed, depth: i }
  })
  return (
    <div className="hidden sm:block sm:border-l sm:border-line-soft sm:pl-5">
      <div className="mb-2.5 flex items-center gap-2 font-condensed text-[0.6875rem] uppercase tracking-wide text-muted">
        <span className={`size-1.5 rounded-full bg-p24-red ${printed ? '' : 'animate-pulse-dot'}`} />
        The wire
      </div>
      <ul className="min-h-[188px] space-y-1.5">
        <AnimatePresence initial={false} mode="popLayout">
          {items.map((item) => (
            <motion.li
              layout
              key={item.n}
              initial={{ opacity: 0, y: -12 }}
              animate={{ opacity: 1 - item.depth * 0.15, y: 0 }}
              exit={{ opacity: 0, transition: { duration: 0.2 } }}
              transition={{ duration: 0.4, ease: EASE_INK }}
              className="flex items-center justify-between gap-2 rounded-md border border-line-soft bg-panel px-2.5 py-1.5 font-condensed text-xs text-ink"
            >
              <span className="truncate">{item.name}</span>
              {item.pulling ? (
                <span className="size-3 shrink-0 animate-spin rounded-full border-[1.5px] border-line border-t-p24-navy" />
              ) : (
                <Check className="size-3.5 shrink-0 text-success" />
              )}
            </motion.li>
          ))}
        </AnimatePresence>
      </ul>
    </div>
  )
}

/** The "printed" moment: a red roller sweeps down the sheet and a stamp lands on the masthead. */
function PressRoller() {
  return (
    <>
      <motion.div
        className="pointer-events-none absolute inset-x-0 h-28 border-b-2 border-p24-red bg-gradient-to-b from-transparent to-p24-red/15"
        initial={{ top: '-30%' }}
        animate={{ top: '105%' }}
        transition={{ duration: 0.7, ease: [0.65, 0, 0.35, 1] }}
      />
      <motion.div
        className="pointer-events-none absolute right-5 top-5 rounded-md border-2 border-p24-red px-2 py-0.5 font-condensed text-xs font-bold uppercase tracking-wide text-p24-red sm:right-7 sm:top-7"
        initial={{ opacity: 0, scale: 1.8, rotate: -14 }}
        animate={{ opacity: 0.9, scale: 1, rotate: -8 }}
        transition={{ delay: 0.35, duration: 0.3, ease: 'backOut' }}
      >
        To the desk
      </motion.div>
    </>
  )
}

function StatusPanel({
  stage,
  printed,
  stalled,
  elapsedMs,
  checkingNow,
  onRetry,
}: {
  stage: PressStage
  printed: boolean
  stalled: boolean
  elapsedMs: number
  checkingNow: boolean
  onRetry: () => void
}) {
  return (
    <div className="rounded-2xl border border-line-soft bg-panel/85 p-4 backdrop-blur sm:p-5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2.5" role="status" aria-live="polite">
          <span
            className={`size-2.5 shrink-0 rounded-full ${printed ? 'bg-success' : 'animate-pulse-dot bg-p24-red'}`}
          />
          <h1 className="display truncate text-lg font-semibold sm:text-xl">
            {printed ? 'Front page is ready' : 'Waking the newsroom…'}
          </h1>
          <span className="sr-only">{stage.label}</span>
        </div>
        <span className="shrink-0 font-condensed text-xs tabular-nums text-muted" title="Time waited">
          {formatElapsed(elapsedMs)}
        </span>
      </div>

      <ol className="mt-4 grid grid-cols-4 gap-1.5" aria-hidden>
        {PRESS_STEPS.map((label, i) => {
          const done = printed || stage.stage > i
          const active = !printed && stage.stage === i
          const fill = done ? 1 : active ? Math.max(0.06, stage.progress) : 0
          return (
            <li key={label} className="min-w-0">
              <div className="relative h-1.5 overflow-hidden rounded-full bg-line-soft">
                <div
                  className={`absolute inset-y-0 left-0 rounded-full transition-[width] duration-500 ${
                    done ? 'bg-p24-navy' : 'bg-p24-red'
                  }`}
                  style={{ width: `${fill * 100}%` }}
                />
                {active && (
                  <div className="absolute inset-0 animate-sheen bg-gradient-to-r from-transparent via-white/60 to-transparent dark:via-white/25" />
                )}
              </div>
              <div
                className={`mt-1.5 hidden truncate font-condensed text-[0.6875rem] uppercase tracking-wide sm:block ${
                  active ? 'text-ink' : done ? 'text-muted' : 'text-faint'
                }`}
              >
                {label}
              </div>
            </li>
          )
        })}
      </ol>
      <p className="mt-2 font-condensed text-[0.6875rem] uppercase tracking-wide text-ink sm:hidden">{stage.label}</p>

      {!stalled && (
        <p className="mt-3 text-xs leading-relaxed text-muted">
          {printed
            ? "Opening the editor's desk…"
            : 'Our server sleeps when no one is using it, so the first visit wakes it up. This usually takes under a minute.'}
        </p>
      )}

      {stalled && !printed && (
        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3 border-t border-line-soft pt-3">
          <p className="text-xs leading-relaxed text-muted">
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
              className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg bg-accent px-3 font-condensed text-sm font-semibold text-on-accent transition-colors hover:bg-accent-hover disabled:opacity-60"
            >
              <RefreshCw className={`size-3.5 ${checkingNow ? 'animate-spin' : ''}`} />
              {checkingNow ? 'Checking…' : 'Retry now'}
            </button>
          </Tip>
        </div>
      )}
    </div>
  )
}
