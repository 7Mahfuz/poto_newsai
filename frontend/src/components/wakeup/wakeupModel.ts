export const PROBE_GRACE_MS = 500
export const HEALTH_TIMEOUT_MS = 12_000
export const POLL_INTERVAL_MS = 2_500
export const STALL_POLL_INTERVAL_MS = 5_000
export const STALL_THRESHOLD_MS = 90_000
export const PREVIEW_MIN_MS = 6_500
export const IGNITED_DURATION_MS = 750

export type WakePhase = 'probing' | 'waking' | 'ignited' | 'ready'

export interface IgnitionStage {
  stage: 0 | 1 | 2 | 3 | 4
  label: string
  intensity: number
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

function lerp(start: number, end: number, t: number): number {
  const clamped = Math.min(1, Math.max(0, t))
  return start + (end - start) * clamped
}

export function getIgnitionStage(elapsedMs: number, phase: WakePhase, stalled: boolean): IgnitionStage {
  if (phase === 'ignited' || phase === 'ready') {
    return { stage: 4, label: 'Hyperdrive engaged — jumping to desk', intensity: 1 }
  }
  if (stalled) {
    return { stage: 3, label: 'Holding burn — awaiting clearance', intensity: 0.58 }
  }
  const ms = Math.max(0, elapsedMs)
  if (ms < 4_000) {
    return {
      stage: 0,
      label: 'Priming thrusters',
      intensity: lerp(0.14, 0.3, ms / 4_000),
    }
  }
  if (ms < 14_000) {
    return {
      stage: 1,
      label: 'Igniting rear boosters',
      intensity: lerp(0.3, 0.56, (ms - 4_000) / 10_000),
    }
  }
  if (ms < 32_000) {
    return {
      stage: 2,
      label: 'Charging warp core',
      intensity: lerp(0.56, 0.82, (ms - 14_000) / 18_000),
    }
  }
  return {
    stage: 3,
    label: 'Holding burn — awaiting clearance',
    intensity: lerp(0.82, 0.9, Math.min(1, (ms - 32_000) / 18_000)),
  }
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
