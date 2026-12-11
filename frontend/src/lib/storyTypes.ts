/** Draft types (News / Event / Funding / Pitch competition), key-date text and link labels. */
import { CalendarDays, HandCoins, Newspaper, Trophy, type LucideIcon } from 'lucide-react'
import { easternDate, isDateOnly } from './format'
import type { KeyDate, SourceLink, StoryType } from './types'

export const STORY_TYPES: { key: StoryType; label: string; plural: string; icon: LucideIcon; chip: string; solid: string; desc: string }[] = [
  {
    key: 'news', label: 'News', plural: 'News', icon: Newspaper,
    chip: 'border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300', solid: 'bg-sky-600 text-white',
    desc: 'A news story: something that happened or was announced.',
  },
  {
    key: 'event', label: 'Event', plural: 'Events', icon: CalendarDays,
    chip: 'border-violet-500/40 bg-violet-500/10 text-violet-700 dark:text-violet-300', solid: 'bg-violet-600 text-white',
    desc: 'An upcoming event: when and where it is, and how to register.',
  },
  {
    key: 'funding', label: 'Funding', plural: 'Funding', icon: HandCoins,
    chip: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300', solid: 'bg-emerald-600 text-white',
    desc: 'Funding: a grant, loan or investment program readers can apply to, or money a company raised.',
  },
  {
    key: 'pitch', label: 'Pitch competition', plural: 'Pitch competitions', icon: Trophy,
    chip: 'border-amber-500/50 bg-amber-500/10 text-amber-800 dark:text-amber-300', solid: 'bg-amber-500 text-black',
    desc: 'A pitch competition, demo day or startup challenge: prizes, deadline and how to enter.',
  },
]

export const storyTypeMeta = (t: StoryType | string | null | undefined) => STORY_TYPES.find((x) => x.key === t) ?? STORY_TYPES[0]

/** "Dec 20" / "Dec 20, 6:00 PM" for a key date, with "· 3 days left" / "· passed" for the editor. */
export function keyDateText(d: KeyDate): string {
  const day = d.date_only ? dayOnly(d.at) : isDateOnly(d.at) ? easternDate(d.at) : timeStamp(d.at)
  return d.time && d.date_only ? `${day}, ${d.time}` : day
}

const dayOnly = (iso: string) => {
  const [y, m, day] = iso.slice(0, 10).split('-').map(Number)
  const date = new Date(y, m - 1, day)
  return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', ...(y !== new Date().getFullYear() ? { year: 'numeric' } : {}) })
}

const timeStamp = (iso: string) =>
  new Date(iso).toLocaleString('en-US', { timeZone: 'America/New_York', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' ET'

/** Days from today (Eastern) to the key date: negative when it has passed. */
export function daysUntil(d: KeyDate): number {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date())
  const target = d.date_only ? d.at.slice(0, 10) : new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(new Date(d.at))
  return Math.round((Date.parse(target) - Date.parse(today)) / 86_400_000)
}

export const LINK_KIND_LABEL: Record<SourceLink['kind'], string> = {
  apply: 'Apply',
  register: 'Register',
  donate: 'Donate',
  volunteer: 'Volunteer',
  participate: 'Take part',
  source: 'Official page',
  link: 'Link',
}

/** The link kinds a reader acts on: listed in the story's "How to get involved" box. */
export const ACTION_LINK_KINDS: SourceLink['kind'][] = ['apply', 'register', 'donate', 'volunteer', 'participate']

/** The box the backend puts at the end of a story (services/links.py BOX_TITLE). */
export const ACTION_BOX_TITLE = 'How to get involved'
