export type TooltipEffect = 'default' | 'ai' | 'hero'
export type TooltipTone = 'accent' | 'info'
export type TooltipSide = 'top' | 'bottom' | 'left' | 'right' | 'auto'
export type ResolvedSide = 'top' | 'bottom' | 'left' | 'right'

export interface TipSpec {
  title: string
  description?: string
  shortcut?: string
  side?: TooltipSide
  effect?: TooltipEffect
  tone?: TooltipTone
  disabledReason?: string
}

export type TipProp = string | TipSpec

export interface TooltipRect {
  left: number
  top: number
  width: number
  height: number
}

export interface TooltipSize {
  width: number
  height: number
}

export interface TooltipPlacementResult {
  side: ResolvedSide
  x: number
  y: number
  caretOffsetPx: number
}

export interface AuraColors {
  primary: string
  secondary: string
}

export const HOVER_OPEN_DELAY_MS = 280
export const FOCUS_OPEN_DELAY_MS = 80
export const WARM_SCRUB_WINDOW_MS = 400
export const CLOSE_DELAY_MS = 100
export const TOOLTIP_OFFSET_PX = 10
export const VIEWPORT_MARGIN_PX = 12

const CARET_SAFE_INSET = 14

export function normalizeTip(tip: TipProp | undefined | null, disabled = false): TipSpec | null {
  if (!tip) return null
  if (typeof tip === 'string') {
    const title = tip.trim()
    if (!title) return null
    return { title, effect: 'default', tone: 'accent', side: 'auto' }
  }
  const title = tip.title.trim()
  if (!title) return null
  return {
    title,
    description: tip.description?.trim() || undefined,
    shortcut: tip.shortcut?.trim() || undefined,
    side: tip.side ?? 'auto',
    effect: tip.effect ?? 'default',
    tone: tip.tone ?? 'accent',
    disabledReason: disabled ? tip.disabledReason?.trim() || undefined : undefined,
  }
}

export function getOpenDelayMs(
  source: 'pointer' | 'focus',
  hasActive: boolean,
  lastClosedAt: number,
  now: number,
): number {
  if (hasActive) return 0
  if (source === 'pointer' && lastClosedAt > 0 && now - lastClosedAt < WARM_SCRUB_WINDOW_MS) {
    return 0
  }
  return source === 'focus' ? FOCUS_OPEN_DELAY_MS : HOVER_OPEN_DELAY_MS
}

function clamp(v: number, min: number, max: number): number {
  return max < min ? min : Math.min(max, Math.max(min, v))
}

function fitsSide(side: ResolvedSide, anchor: TooltipRect, card: TooltipSize, viewport: TooltipSize): boolean {
  const m = VIEWPORT_MARGIN_PX
  const gap = TOOLTIP_OFFSET_PX
  if (side === 'top') return anchor.top - gap - card.height >= m
  if (side === 'bottom') return anchor.top + anchor.height + gap + card.height <= viewport.height - m
  if (side === 'left') return anchor.left - gap - card.width >= m
  return anchor.left + anchor.width + gap + card.width <= viewport.width - m
}

function sideOrder(preferred: TooltipSide): ResolvedSide[] {
  if (preferred === 'top' || preferred === 'auto') return ['top', 'bottom', 'right', 'left']
  if (preferred === 'bottom') return ['bottom', 'top', 'right', 'left']
  if (preferred === 'right') return ['right', 'left', 'top', 'bottom']
  return ['left', 'right', 'top', 'bottom']
}

function fallbackBestSide(anchor: TooltipRect, viewport: TooltipSize): ResolvedSide {
  const space: Record<ResolvedSide, number> = {
    top: anchor.top,
    bottom: viewport.height - (anchor.top + anchor.height),
    left: anchor.left,
    right: viewport.width - (anchor.left + anchor.width),
  }
  return (['top', 'bottom', 'right', 'left'] as const).reduce((best, s) => (space[s] > space[best] ? s : best), 'top')
}

export function computeTooltipPosition(
  anchor: TooltipRect,
  card: TooltipSize,
  viewport: TooltipSize,
  preferredSide: TooltipSide = 'auto',
): TooltipPlacementResult {
  const order = sideOrder(preferredSide)
  const side = order.find((s) => fitsSide(s, anchor, card, viewport)) ?? fallbackBestSide(anchor, viewport)

  const m = VIEWPORT_MARGIN_PX
  const gap = TOOLTIP_OFFSET_PX
  const anchorCenterX = anchor.left + anchor.width / 2
  const anchorCenterY = anchor.top + anchor.height / 2

  let rawX = anchorCenterX - card.width / 2
  let rawY = anchorCenterY - card.height / 2

  if (side === 'top') rawY = anchor.top - gap - card.height
  else if (side === 'bottom') rawY = anchor.top + anchor.height + gap
  else if (side === 'left') rawX = anchor.left - gap - card.width
  else rawX = anchor.left + anchor.width + gap

  const x = Math.round(clamp(rawX, m, viewport.width - card.width - m))
  const y = Math.round(clamp(rawY, m, viewport.height - card.height - m))

  const caretOffsetPx =
    side === 'top' || side === 'bottom'
      ? Math.round(clamp(anchorCenterX - x, CARET_SAFE_INSET, Math.max(CARET_SAFE_INSET, card.width - CARET_SAFE_INSET)))
      : Math.round(clamp(anchorCenterY - y, CARET_SAFE_INSET, Math.max(CARET_SAFE_INSET, card.height - CARET_SAFE_INSET)))

  return { side, x, y, caretOffsetPx }
}

export function resolveAuraColors(theme: 'light' | 'claude' | 'leaf' | 'dark', tone: TooltipTone): AuraColors {
  if (theme === 'claude' && tone !== 'info') return { primary: '#c15f3c', secondary: '#f09d51' }
  if (theme === 'leaf' && tone !== 'info') return { primary: '#3b7a4a', secondary: '#8fc16a' }
  if (tone === 'info') {
    return theme === 'dark'
      ? { primary: '#7fb2e5', secondary: '#b5a2f2' }
      : { primary: '#2f6fa8', secondary: '#7b5bc9' }
  }
  return theme === 'dark'
    ? { primary: '#8fb6d0', secondary: '#d4e0e8' }
    : { primary: '#5280a0', secondary: '#8fb6d0' }
}
