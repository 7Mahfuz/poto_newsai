import { withoutPictures } from './bodyImages'
import { ACTION_BOX_TITLE } from './storyTypes'

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
// The "How to get involved" link box at the end of a story (a markdown block quote): not counted.
const BOX = new RegExp(String.raw`(?:^|\n)[ \t]*> \*\*` + escape(ACTION_BOX_TITLE) + String.raw`\*\*[^\n]*(?:\n[ \t]*>[^\n]*)*\n?`)
// A word: letters or digits, joined by an apostrophe, dot, comma or hyphen ("don't", "$1.5", "1,200", "co-founder").
const WORD = /[\p{L}\p{N}]+(?:['’.,-][\p{L}\p{N}]+)*/gu

/** Words a reader sees in a story's body. Counts the same way as the server (backend draft_info.word_count):
 *  link texts count; addresses, markdown marks and the link box don't. */
export function wordCount(md: string | null | undefined): number {
  const text = withoutPictures(md ?? '')
    .replace(BOX, '\n')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ')
  return text.match(WORD)?.length ?? 0
}

/** "612 words · 3 min read" (about 230 words a minute). */
export function wordsLabel(n: number): string {
  if (!n) return 'No words yet'
  return `${n.toLocaleString()} word${n === 1 ? '' : 's'} · ${Math.max(1, Math.round(n / 230))} min read`
}

export const MIN_WORDS = 50
export const MAX_WORDS = 3000

/** Quick choices for a rewrite's length. */
export const LENGTH_PRESETS: { label: string; min: number | null; max: number | null }[] = [
  // Auto: the app's own length, 700–800 words or 900–1,000 when the sources are detailed.
  { label: 'Auto', min: null, max: null },
  { label: 'Short', min: 250, max: 350 },
  { label: 'Standard', min: 700, max: 800 },
  { label: 'Long', min: 900, max: 1000 },
]

export interface RewritePrefs {
  min: number | null
  max: number | null
  useWeb: boolean
}

const PREFS_KEY = 'newsai.rewrite'

/** The editor's last length and "read the web" choice, kept per browser. Reading the web is on until switched off. */
export function loadRewritePrefs(): RewritePrefs {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}')
    const num = (v: unknown) => (typeof v === 'number' && v >= MIN_WORDS && v <= MAX_WORDS ? v : null)
    return { min: num(p.min), max: num(p.max), useWeb: p.useWeb !== false }
  } catch {
    return { min: null, max: null, useWeb: true }
  }
}

export function saveRewritePrefs(p: RewritePrefs) {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p))
  } catch {
    /* private mode: the choice just isn't remembered */
  }
}

/** Why a word range can't be used, or null when it's fine (both empty = any length). */
export function rangeProblem(min: number | null, max: number | null): string | null {
  for (const v of [min, max]) {
    if (v !== null && (v < MIN_WORDS || v > MAX_WORDS)) return `Word counts go from ${MIN_WORDS} to ${MAX_WORDS.toLocaleString()}.`
  }
  if (min !== null && max !== null && min > max) return 'The “from” number is bigger than the “to” number.'
  return null
}
