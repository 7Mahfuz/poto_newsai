import { clsx } from 'clsx'
import { Sparkles } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import {
  Suspense,
  cloneElement,
  createContext,
  isValidElement,
  lazy,
  useCallback,
  useContext,
  useEffect,
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import type { FocusEvent, PointerEvent, ReactElement, ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useTheme } from '../lib/theme'
import {
  CLOSE_DELAY_MS,
  computeTooltipPosition,
  getOpenDelayMs,
  normalizeTip,
} from '../lib/tooltipModel'
import type { TipProp, TipSpec, TooltipPlacementResult } from '../lib/tooltipModel'

const LazyAuraCanvas = lazy(() => import('./TooltipAuraCanvas'))

interface ActiveTooltip {
  id: string
  spec: TipSpec
  anchorEl: Element
}

interface TooltipApi {
  activeId: string | null
  openWithDelay: (id: string, spec: TipSpec, anchorEl: Element, source: 'pointer' | 'focus') => void
  scheduleClose: (id: string) => void
  dismissNow: () => void
}

const TooltipContext = createContext<TooltipApi | null>(null)

export function TooltipProvider({ children }: { children: ReactNode }) {
  const [active, setActive] = useState<ActiveTooltip | null>(null)
  const [auraEnabled, setAuraEnabled] = useState(false)
  const activeRef = useRef<ActiveTooltip | null>(null)

  useEffect(() => {
    activeRef.current = active
  }, [active])

  const openTimer = useRef<number | null>(null)
  const closeTimer = useRef<number | null>(null)
  const lastClosedAt = useRef(0)
  const lastPointerType = useRef<'mouse' | 'pen' | 'touch' | ''>('')

  const clearTimers = useCallback(() => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current)
      openTimer.current = null
    }
    if (closeTimer.current !== null) {
      window.clearTimeout(closeTimer.current)
      closeTimer.current = null
    }
  }, [])

  const dismissNow = useCallback(() => {
    clearTimers()
    if (activeRef.current) lastClosedAt.current = Date.now()
    setActive(null)
  }, [clearTimers])

  const openWithDelay = useCallback(
    (id: string, spec: TipSpec, anchorEl: Element, source: 'pointer' | 'focus') => {
      if (source === 'focus' && lastPointerType.current === 'touch') return
      clearTimers()
      const show = () => {
        if (spec.effect === 'ai' || spec.effect === 'hero') setAuraEnabled(true)
        setActive({ id, spec, anchorEl })
      }
      const delay = getOpenDelayMs(source, Boolean(activeRef.current), lastClosedAt.current, Date.now())
      if (delay === 0) {
        show()
        return
      }
      openTimer.current = window.setTimeout(() => {
        openTimer.current = null
        if (anchorEl.isConnected) show()
      }, delay)
    },
    [clearTimers],
  )

  const scheduleClose = useCallback((id: string) => {
    if (openTimer.current !== null) {
      window.clearTimeout(openTimer.current)
      openTimer.current = null
    }
    if (closeTimer.current !== null) window.clearTimeout(closeTimer.current)
    closeTimer.current = window.setTimeout(() => {
      closeTimer.current = null
      setActive((cur) => {
        if (cur && cur.id === id) {
          lastClosedAt.current = Date.now()
          return null
        }
        return cur
      })
    }, CLOSE_DELAY_MS)
  }, [])

  useEffect(() => {
    const onPointerDown = (e: globalThis.PointerEvent) => {
      lastPointerType.current = (e.pointerType as 'mouse' | 'pen' | 'touch') || 'mouse'
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismissNow()
    }
    const onScroll = () => {
      if (activeRef.current) dismissNow()
    }
    const onBlur = () => dismissNow()
    window.addEventListener('pointerdown', onPointerDown, true)
    window.addEventListener('keydown', onKey)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('blur', onBlur)
    window.addEventListener('popstate', onBlur)
    return () => {
      clearTimers()
      window.removeEventListener('pointerdown', onPointerDown, true)
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('blur', onBlur)
      window.removeEventListener('popstate', onBlur)
    }
  }, [clearTimers, dismissNow])

  const api = useMemo<TooltipApi>(
    () => ({
      activeId: active?.id ?? null,
      openWithDelay,
      scheduleClose,
      dismissNow,
    }),
    [active?.id, dismissNow, openWithDelay, scheduleClose],
  )

  return (
    <TooltipContext.Provider value={api}>
      {children}
      <TooltipViewport active={active} auraEnabled={auraEnabled} onAnchorDetached={dismissNow} />
    </TooltipContext.Provider>
  )
}

type TriggerChildProps = {
  onPointerEnter?: (e: PointerEvent<Element>) => void
  onPointerLeave?: (e: PointerEvent<Element>) => void
  onPointerDown?: (e: PointerEvent<Element>) => void
  onFocus?: (e: FocusEvent<Element>) => void
  onBlur?: (e: FocusEvent<Element>) => void
  'aria-describedby'?: string
}

export function Tip({
  tip,
  disabled = false,
  className,
  block = false,
  children,
}: {
  tip?: TipProp
  disabled?: boolean
  className?: string
  block?: boolean
  children: ReactElement<TriggerChildProps>
}) {
  const ctx = useContext(TooltipContext)
  const id = useId()
  const spec = useMemo(() => normalizeTip(tip, disabled), [tip, disabled])

  if (!spec || !ctx) return children

  const isOpen = ctx.activeId === id
  const { openWithDelay, scheduleClose, dismissNow } = ctx

  const onEnter = (e: PointerEvent<Element>) => {
    if (e.pointerType === 'touch') return
    openWithDelay(id, spec, e.currentTarget, 'pointer')
  }

  const onLeave = (e: PointerEvent<Element>) => {
    if (e.pointerType === 'touch') return
    scheduleClose(id)
  }

  const onDown = () => {
    dismissNow()
  }

  const onFocus = (e: FocusEvent<Element>) => {
    if (disabled || e.currentTarget.matches(':focus-visible')) {
      openWithDelay(id, spec, e.currentTarget, 'focus')
    }
  }

  const onBlur = () => {
    scheduleClose(id)
  }

  if (disabled) {
    return (
      <span
        tabIndex={0}
        aria-describedby={isOpen ? id : undefined}
        onPointerEnter={onEnter}
        onPointerLeave={onLeave}
        onPointerDown={onDown}
        onFocus={onFocus}
        onBlur={onBlur}
        className={clsx(block ? 'block w-full' : 'inline-flex', 'cursor-not-allowed', className)}
      >
        {children}
      </span>
    )
  }

  if (!isValidElement<TriggerChildProps>(children)) return children

  const prev = children.props
  return cloneElement(children, {
    'aria-describedby': [prev['aria-describedby'], isOpen ? id : undefined].filter(Boolean).join(' ') || undefined,
    onPointerEnter: (e: PointerEvent<Element>) => {
      prev.onPointerEnter?.(e)
      onEnter(e)
    },
    onPointerLeave: (e: PointerEvent<Element>) => {
      prev.onPointerLeave?.(e)
      onLeave(e)
    },
    onPointerDown: (e: PointerEvent<Element>) => {
      prev.onPointerDown?.(e)
      onDown()
    },
    onFocus: (e: FocusEvent<Element>) => {
      prev.onFocus?.(e)
      onFocus(e)
    },
    onBlur: (e: FocusEvent<Element>) => {
      prev.onBlur?.(e)
      onBlur()
    },
  })
}

function TooltipViewport({
  active,
  auraEnabled,
  onAnchorDetached,
}: {
  active: ActiveTooltip | null
  auraEnabled: boolean
  onAnchorDetached: () => void
}) {
  const { resolved } = useTheme()
  const hostRef = useRef<HTMLDivElement | null>(null)
  const cardRef = useRef<HTMLDivElement | null>(null)
  const [layout, setLayout] = useState<{ pos: TooltipPlacementResult; width: number; height: number }>({
    pos: { side: 'top', x: -9999, y: -9999, caretOffsetPx: 24 },
    width: 200,
    height: 52,
  })
  const [webglUnsupported, setWebglUnsupported] = useState(false)
  const [reducedMotion, setReducedMotion] = useState(() =>
    typeof window !== 'undefined' ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : false,
  )

  const isFeatured = Boolean(active && (active.spec.effect === 'ai' || active.spec.effect === 'hero'))

  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReducedMotion(media.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  // Keep the portal in the Top Layer above any active <dialog>.showModal().
  useLayoutEffect(() => {
    const el = hostRef.current as (HTMLDivElement & { showPopover?: () => void; hidePopover?: () => void }) | null
    if (!el || typeof el.showPopover !== 'function') return
    if (active) {
      try {
        if (el.matches(':popover-open')) el.hidePopover?.()
        el.showPopover()
      } catch {
        /* fallback to fixed z-index */
      }
    } else {
      const t = window.setTimeout(() => {
        try {
          if (el.matches(':popover-open')) el.hidePopover?.()
        } catch {
          /* ignore */
        }
      }, 240)
      return () => window.clearTimeout(t)
    }
    return undefined
  }, [active])

  const measure = useCallback(() => {
    if (!active || !cardRef.current) return
    if (!active.anchorEl.isConnected) {
      onAnchorDetached()
      return
    }
    const rect = active.anchorEl.getBoundingClientRect()
    const cardRect = cardRef.current.getBoundingClientRect()
    if (cardRect.width === 0 || cardRect.height === 0) return
    setLayout({
      pos: computeTooltipPosition(
        { left: rect.left, top: rect.top, width: rect.width, height: rect.height },
        { width: cardRect.width, height: cardRect.height },
        { width: window.innerWidth, height: window.innerHeight },
        active.spec.side,
      ),
      width: cardRect.width,
      height: cardRect.height,
    })
  }, [active, onAnchorDetached])

  useLayoutEffect(() => {
    if (!active) return
    measure()
    const card = cardRef.current
    if (!card || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(measure)
    ro.observe(card)
    window.addEventListener('resize', measure)
    return () => {
      ro.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [active, measure])

  const auraTarget = useMemo(
    () => ({
      active: Boolean(isFeatured && layout.pos.x > -9000),
      x: layout.pos.x,
      y: layout.pos.y,
      width: layout.width,
      height: layout.height,
      tone: active?.spec.tone ?? 'accent',
      theme: resolved,
    }),
    [active?.spec.tone, isFeatured, layout.height, layout.pos.x, layout.pos.y, layout.width, resolved],
  )

  const slideOffset =
    reducedMotion
      ? { x: 0, y: 0 }
      : layout.pos.side === 'top'
        ? { x: 0, y: 4 }
        : layout.pos.side === 'bottom'
          ? { x: 0, y: -4 }
          : layout.pos.side === 'left'
            ? { x: 4, y: 0 }
            : { x: -4, y: 0 }

  if (typeof document === 'undefined') return null

  return createPortal(
    <div
      ref={hostRef}
      popover="manual"
      className="pointer-events-none fixed inset-0 z-[70] m-0 h-full w-full overflow-visible border-0 bg-transparent p-0"
    >
      {auraEnabled && !reducedMotion && !webglUnsupported && (
        <Suspense fallback={null}>
          <LazyAuraCanvas target={auraTarget} onUnsupported={() => setWebglUnsupported(true)} />
        </Suspense>
      )}
      <AnimatePresence>
        {active && (
          <motion.div
            key="editorial-tooltip"
            ref={cardRef}
            id={active.id}
            role="tooltip"
            initial={{ opacity: 0, scale: reducedMotion ? 1 : 0.96, x: slideOffset.x, y: slideOffset.y }}
            animate={{ opacity: 1, scale: 1, x: 0, y: 0 }}
            exit={{ opacity: 0, scale: reducedMotion ? 1 : 0.97 }}
            transition={{ duration: reducedMotion ? 0.08 : 0.14, ease: [0.2, 0.7, 0.2, 1] }}
            style={{ left: layout.pos.x, top: layout.pos.y }}
            className={clsx(
              'fixed max-w-[280px] rounded-xl border border-line bg-panel/95 px-3 py-2 text-left text-ink shadow-[0_14px_34px_-12px_rgba(0,0,0,0.34)] backdrop-blur-md',
              isFeatured && (reducedMotion || webglUnsupported) && (
                active.spec.tone === 'info'
                  ? 'ring-1 ring-info/45 shadow-[0_0_24px_-6px_var(--c-info)]'
                  : 'ring-1 ring-accent/45 shadow-[0_0_24px_-6px_var(--c-accent)]'
              ),
            )}
          >
            {isFeatured && (
              <span
                aria-hidden
                className="absolute inset-x-3 top-0 h-[2px] rounded-full opacity-90"
                style={{
                  background:
                    active.spec.tone === 'info'
                      ? 'linear-gradient(90deg, transparent, var(--c-info), transparent)'
                      : 'linear-gradient(90deg, transparent, var(--c-accent), transparent)',
                }}
              />
            )}

            <div className="flex items-center gap-2">
              {active.spec.effect === 'ai' && (
                <Sparkles className={clsx('size-3 shrink-0', active.spec.tone === 'info' ? 'text-info' : 'text-accent')} />
              )}
              {active.spec.effect === 'hero' && (
                <span className={clsx('size-1.5 shrink-0 rounded-full', active.spec.tone === 'info' ? 'bg-info' : 'bg-accent')} />
              )}
              <span className="text-[0.78125rem] font-medium leading-snug text-ink">{active.spec.title}</span>
              {active.spec.shortcut && (
                <kbd className="ml-auto shrink-0 rounded border border-line bg-panel-2 px-1.5 py-0.5 font-mono text-[0.625rem] text-muted">
                  {active.spec.shortcut}
                </kbd>
              )}
            </div>

            {active.spec.description && (
              <p className="mt-0.5 whitespace-pre-line text-[0.75rem] leading-snug text-muted">{active.spec.description}</p>
            )}

            {active.spec.disabledReason && (
              <p className="mt-1 border-t border-line-soft pt-1 text-[0.6875rem] font-medium leading-snug text-accent">
                {active.spec.disabledReason}
              </p>
            )}

            <Caret side={layout.pos.side} offsetPx={layout.pos.caretOffsetPx} />
          </motion.div>
        )}
      </AnimatePresence>
    </div>,
    document.body,
  )
}

function Caret({ side, offsetPx }: { side: TooltipPlacementResult['side']; offsetPx: number }) {
  const style =
    side === 'top'
      ? { left: offsetPx - 4, bottom: -5 }
      : side === 'bottom'
        ? { left: offsetPx - 4, top: -5 }
        : side === 'left'
          ? { top: offsetPx - 4, right: -5 }
          : { top: offsetPx - 4, left: -5 }

  return (
    <span
      aria-hidden
      style={style}
      className={clsx(
        'absolute size-2 rotate-45 bg-panel',
        side === 'top' && 'border-b border-r border-line',
        side === 'bottom' && 'border-l border-t border-line',
        side === 'left' && 'border-r border-t border-line',
        side === 'right' && 'border-b border-l border-line',
      )}
    />
  )
}
