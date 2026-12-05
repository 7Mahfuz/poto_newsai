export const PROBE_GRACE_MS = 500
export const HEALTH_TIMEOUT_MS = 12_000
export const POLL_INTERVAL_MS = 2_500
export const STALL_POLL_INTERVAL_MS = 5_000
export const STALL_THRESHOLD_MS = 90_000
export const PREVIEW_MIN_MS = 6_500
/** How long the "front page printed" moment plays before the desk appears. */
export const IGNITED_DURATION_MS = 1_100

export type WakePhase = 'probing' | 'waking' | 'ignited' | 'ready'

/** The four steps shown on the wake-up progress rail, in order. */
export const PRESS_STEPS = ['Opening the wire', 'Pulling sources', 'Ranking stories', 'Setting the page'] as const

export interface PressStage {
  /** Index into PRESS_STEPS; 4 means the page is printed. */
  stage: 0 | 1 | 2 | 3 | 4
  label: string
  /** 0..1 progress through the current step. */
  progress: number
}

export function isWakeupPreview(search: string): boolean {
  const value = new URLSearchParams(search).get('wakeup')
  return value === '1' || value === 'true'
}

export function formatElapsed(elapsedMs: number): string {
  const totalSeconds = Math.max(0, Math.floor(elapsedMs / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

export function nextPollDelayMs(elapsedMs: number): number {
  return elapsedMs >= STALL_THRESHOLD_MS ? STALL_POLL_INTERVAL_MS : POLL_INTERVAL_MS
}

function clamp01(t: number): number {
  return Math.min(1, Math.max(0, t))
}

/**
 * Where the cold start "is" on the rail. Render's free tier usually wakes in 30–60s, so the steps
 * are paced to that; the last step eases toward full and never claims to be done before the API is.
 */
export function getPressStage(elapsedMs: number, phase: WakePhase, stalled: boolean): PressStage {
  if (phase === 'ignited' || phase === 'ready') {
    return { stage: 4, label: 'Front page ready — opening the desk', progress: 1 }
  }
  if (stalled) {
    return { stage: 3, label: 'Holding the front page', progress: 0.9 }
  }
  const ms = Math.max(0, elapsedMs)
  if (ms < 4_000) return { stage: 0, label: PRESS_STEPS[0], progress: clamp01(ms / 4_000) }
  if (ms < 14_000) return { stage: 1, label: PRESS_STEPS[1], progress: clamp01((ms - 4_000) / 10_000) }
  if (ms < 32_000) return { stage: 2, label: PRESS_STEPS[2], progress: clamp01((ms - 14_000) / 18_000) }
  // Ease out: fast at first, then creeping toward 90% so the bar keeps moving without "finishing".
  const t = clamp01((ms - 32_000) / 40_000)
  return { stage: 3, label: PRESS_STEPS[3], progress: 0.9 * (1 - (1 - t) ** 2) }
}

export async function checkHealth(
  baseUrl: string,
  signal?: AbortSignal,
  fetchImpl: typeof fetch = fetch,
): Promise<boolean> {
  try {
    const res = await fetchImpl(`${baseUrl}/api/health`, {
      method: 'GET',
      cache: 'no-store',
      signal,
    })
    if (!res.ok) return false
    const body: unknown = await res.json()
    return typeof body === 'object' && body !== null && (body as { ok?: unknown }).ok === true
  } catch {
    return false
  }
}
