const rtf = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

export function ago(iso: string | null | undefined): string {
  if (!iso) return 'never'
  const diff = (new Date(iso).getTime() - Date.now()) / 1000
  const abs = Math.abs(diff)
  if (abs < 45) return diff < 0 ? 'just now' : 'in a moment'
  if (abs < 3600) return rtf.format(Math.round(diff / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), 'hour')
  return rtf.format(Math.round(diff / 86400), 'day')
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return '--:--'
  return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export function duration(start: string, end: string | null): string {
  const ms = (end ? new Date(end).getTime() : Date.now()) - new Date(start).getTime()
  const s = Math.max(0, Math.round(ms / 1000))
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`
}

export function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

export function pct(n: number | null | undefined): string {
  return n === null || n === undefined ? '—' : `${Math.round(n * 100)}%`
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`
}

/** Turn AI provider error dumps into one readable line. */
export function friendlyAiError(raw: string): string {
  if (/rate.?limit|429|quota/i.test(raw)) return 'the AI providers were rate-limited.'
  if (/not configured|No AI keys/i.test(raw)) return 'no AI provider is configured.'
  if (/no body|no extracted source text/i.test(raw)) return 'the AI returned an empty article.'
  const first = raw.replace(/^\w+Error:\s*/, '').split(' | ')[0]
  return first.length > 160 ? `${first.slice(0, 160)}…` : first
}

const easternClock = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const easternDay = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric', year: 'numeric' })

/** True when a source gave only a date: the backend stores those as midnight Eastern. */
export function isDateOnly(iso: string): boolean {
  return easternClock.format(new Date(iso)) === '00:00'
}

/** "Dec 9" (year added when it is not this year), for a date-only value. */
export function easternDate(iso: string): string {
  const s = easternDay.format(new Date(iso))
  return s.endsWith(String(new Date().getFullYear())) ? s.replace(/, \d{4}$/, '') : s
}
