/**
 * How a long recording is cut before it is transcribed. Pure functions (no browser APIs), so they can be
 * unit-tested in Node.
 */

/** Keep in step with backend/app/services/llm/speech.py MAX_AUDIO_BYTES (19 MB). */
export const MAX_PART_BYTES = 19 * 1024 * 1024
/** Opus at 32 kbps is about 2.4 MB per 10 minutes; WAV (the fallback) is 1.9 MB a minute, so its parts are shorter. */
export const PART_SECONDS = { opus: 600, wav: 300 } as const
/** Audio files the speech services take as they are, without cutting. */
export const DIRECT_EXTS = ['mp3', 'm4a', 'mp4', 'wav', 'webm', 'ogg', 'oga', 'opus', 'flac', 'mpeg', 'mpga', 'aac']
const VIDEO_EXTS = ['mp4', 'mov', 'm4v', 'mkv', 'webm', '3gp']

export type PartPlan = { n: number; start: number; end: number }

/** Parts of at most `partSeconds`; a short last bit (under a minute) joins the part before it. */
export function planParts(duration: number, partSeconds: number): PartPlan[] {
  if (!(duration > 0)) return []
  const parts: PartPlan[] = []
  let start = 0
  while (start < duration) {
    let end = Math.min(duration, start + partSeconds)
    if (duration - end < 60) end = duration
    parts.push({ n: parts.length + 1, start, end })
    start = end
  }
  return parts
}

/** A file small enough, and in a format the speech services read, is sent as one part, untouched. */
export function canSendWhole(file: { name: string; type: string; size: number }): boolean {
  const ext = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : ''
  return file.size <= MAX_PART_BYTES && DIRECT_EXTS.includes(ext) && !file.type.startsWith('video/') && !(ext === 'mp4' && file.size > 15 * 1024 * 1024)
}

export function looksLikeVideo(file: { name: string; type: string }): boolean {
  const ext = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : ''
  return file.type.startsWith('video/') || (VIDEO_EXTS.includes(ext) && !file.type.startsWith('audio/'))
}

/** 3725 -> "1 h 2 min", 95 -> "2 min". */
export function longDuration(seconds: number | null | undefined): string {
  if (!seconds || seconds < 0) return ''
  const m = Math.round(seconds / 60)
  if (m < 60) return `${Math.max(1, m)} min`
  return `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`
}

/** Same key for the same file, so choosing it again resumes instead of starting over. */
export const fileKey = (wsId: number, f: { name: string; size: number; lastModified?: number }) => `${wsId}:${f.name}:${f.size}:${f.lastModified ?? 0}`
