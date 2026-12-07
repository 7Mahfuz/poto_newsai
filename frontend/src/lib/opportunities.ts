import type { Opportunity, OpportunityKind, OpportunityStatus } from './types.ts' // .ts: also loaded by node --test

const APPLY_COPY = {
  reads: 'the name, amount, deadline, who can apply and the apply link',
  deadlineLabel: 'Deadline to apply',
  applyLabel: 'Apply link',
  applyHint: 'Where people apply or register.',
  applyButton: 'Apply',
  eligibilityLabel: 'Who can apply',
  detailsHint: 'What applicants get and how it works.',
  findHelp:
    'Looks through the news NewsAI collected in the last 45 days and runs regional news searches. The AI keeps only open ones, which wait in To review. Takes about 30 seconds.',
  openWord: 'open',
  closedWord: 'closed',
}

type KindCopy = {
  title: string
  one: string
  many: string
  /** "a funding program", "an event" */
  a: string
  intro: string
  amountLabel: string
  amountHint: string
  eventLabel: string
  examples: string
  /** What the AI fills in from a pasted link. */
  reads: string
  deadlineLabel: string
  applyLabel: string
  applyHint: string
  /** The button on a Live card. */
  applyButton: string
  eligibilityLabel: string
  detailsHint: string
  titlePlaceholder: string
  /** Where Find new looks. */
  findHelp: string
  /** "open" funding programs, "upcoming" events */
  openWord: string
  closedWord: string
  /** Part of a download's file name. */
  slug: string
}

/** Wording for each page, so Funding, Pitch competitions and Events read naturally. */
export const KIND_COPY: Record<OpportunityKind, KindCopy> = {
  funding: {
    title: 'Funding',
    one: 'funding program',
    many: 'funding programs',
    intro: 'Grants, loans and investment programs for businesses, startups and nonprofits in Maryland, DC, Virginia and Pennsylvania.',
    amountLabel: 'Amount',
    amountHint: 'As the page says it, for example "Up to $100,000".',
    eventLabel: 'Info session or start date',
    examples: 'a grant, loan fund or investment program page',
    ...APPLY_COPY,
    a: 'a funding program',
    titlePlaceholder: 'TEDCO Builder Fund',
    slug: 'funding',
  },
  pitch: {
    title: 'Pitch competitions',
    one: 'pitch competition',
    many: 'pitch competitions',
    intro: 'Pitch competitions, demo days and startup contests in the region, with the prizes and how to enter.',
    amountLabel: 'Prize',
    amountHint: 'For example "$10,000 first prize".',
    eventLabel: 'Pitch day',
    examples: 'a pitch competition or demo day page',
    ...APPLY_COPY,
    a: 'a pitch competition',
    titlePlaceholder: 'Baltimore Startup Pitch Night',
    slug: 'pitch-competitions',
  },
  event: {
    title: 'Events',
    one: 'event',
    many: 'events',
    a: 'an event',
    intro:
      'Networking events, meetups, workshops and conferences for entrepreneurs, startups, small businesses and nonprofits in Maryland, DC, Virginia and Pennsylvania.',
    amountLabel: 'Cost',
    amountHint: 'As the page says it, for example "Free" or "$25".',
    eventLabel: 'Event day',
    examples: 'an event page (Eventbrite, Meetup, an organization’s calendar)',
    reads: 'the name, day and time, place, cost and the registration link',
    deadlineLabel: 'Register by',
    applyLabel: 'Registration link',
    applyHint: 'Where people sign up or get tickets.',
    applyButton: 'Register',
    eligibilityLabel: 'Who it’s for',
    detailsHint: 'Agenda, speakers, what attendees get.',
    titlePlaceholder: 'Baltimore Founders Breakfast',
    findHelp:
      'Reads the event feeds of the Potomac24 organizations plus Meetup and Eventbrite listings for the region, then the news NewsAI collected and regional news searches. The AI keeps only events that matter to Potomac24 readers; they wait in To review. Takes 1 to 2 minutes.',
    openWord: 'upcoming',
    closedWord: 'past',
    slug: 'events',
  },
}

export const STATUS_COPY: Record<OpportunityStatus, { tab: string; help: string }> = {
  approved: { tab: 'Live', help: 'Checked by an editor and ready to share.' },
  review: { tab: 'To review', help: 'Found by search or saved for later. Approve the real ones, hide the rest.' },
  hidden: { tab: 'Hidden', help: "Not shown anywhere. A search won't bring these back." },
}

export const STATUS_ORDER: OpportunityStatus[] = ['approved', 'review', 'hidden']
export const REGIONS = ['MD', 'DC', 'VA', 'PA'] as const

/** "2027-03-04" as a local date (new Date("2027-03-04") would be UTC and can show the day before). */
export function parseDay(day: string | null | undefined): Date | null {
  if (!day) return null
  const [y, m, d] = day.split('-').map(Number)
  if (!y || !m || !d) return null
  return new Date(y, m - 1, d)
}

export function startOfDay(now: Date): Date {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate())
}

export function daysUntil(day: string | null | undefined, today: Date): number | null {
  const d = parseDay(day)
  if (!d) return null
  return Math.round((d.getTime() - startOfDay(today).getTime()) / 86_400_000)
}

export function formatDay(day: string | null | undefined, today: Date): string {
  const d = parseDay(day)
  if (!d) return ''
  return d.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== today.getFullYear() ? { year: 'numeric' } : {}),
  })
}

/** When an event is: "Sat, Dec 12 · 6:00 PM" (the time only when known). */
export function eventWhen(day: string | null | undefined, time: string | null | undefined, today: Date): string {
  const d = parseDay(day)
  if (!d) return time ?? ''
  const date = d.toLocaleDateString('en-US', {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    ...(d.getFullYear() !== today.getFullYear() ? { year: 'numeric' } : {}),
  })
  return time ? `${date} · ${time}` : date
}

export type DeadlineTone = 'urgent' | 'soon' | 'normal' | 'closed' | 'none'

/** Plain-words deadline: "Closes in 6 days", "Pitch day tomorrow", "Closed Mar 4", "No deadline stated".
 *  Events count down to their day: "Today", "In 3 days", "Dec 12", "Ended Dec 1". */
export function deadlineLabel(
  o: Pick<Opportunity, 'kind' | 'deadline' | 'event_date' | 'closes_on'>,
  today: Date,
): { text: string; tone: DeadlineTone } {
  if (o.kind === 'event') {
    const day = o.event_date ?? o.closes_on
    const n = daysUntil(day, today)
    if (n === null) return { text: 'Date not stated', tone: 'none' }
    if (n < 0) return { text: `Ended ${formatDay(day, today)}`, tone: 'closed' }
    if (n === 0) return { text: 'Today', tone: 'urgent' }
    if (n === 1) return { text: 'Tomorrow', tone: 'urgent' }
    if (n <= 7) return { text: `In ${n} days`, tone: 'soon' }
    return { text: formatDay(day, today), tone: 'normal' }
  }
  const day = o.closes_on ?? o.deadline ?? o.event_date
  const n = daysUntil(day, today)
  if (n === null) return { text: 'No deadline stated', tone: 'none' }
  const eventOnly = !o.deadline
  const what = eventOnly ? (o.kind === 'pitch' ? 'Pitch day' : 'Starts') : 'Closes'
  if (n < 0) return { text: `${eventOnly ? 'Ended' : 'Closed'} ${formatDay(day, today)}`, tone: 'closed' }
  if (n === 0) return { text: `${what} today`, tone: 'urgent' }
  if (n === 1) return { text: `${what} tomorrow`, tone: 'urgent' }
  if (n <= 7) return { text: `${what} in ${n} days`, tone: 'urgent' }
  if (n <= 30) return { text: `${what} in ${n} days`, tone: 'soon' }
  return { text: `${what} ${formatDay(day, today)}`, tone: 'normal' }
}

export function regionSet(region: string | null | undefined): Set<string> {
  const s = new Set<string>()
  for (const part of (region ?? '').split(',')) {
    const v = part.trim()
    if (v) s.add(v === 'National' ? 'National' : v.toUpperCase())
  }
  return s
}

/** Back to "MD, DC" in a fixed order; "National" stands alone. */
export function regionString(set: Set<string>): string | null {
  if (set.has('National')) return 'National'
  const codes = REGIONS.filter((r) => set.has(r))
  return codes.length ? codes.join(', ') : null
}

export function isWebLink(value: string): boolean {
  return /^https?:\/\/[^\s/]+\.[^\s]+$/i.test(value.trim())
}

const FOUND_VIA: Record<Opportunity['found_via'], string> = {
  search: 'Found by search',
  link: 'Added from a link',
  manual: 'Added by hand',
}
export const foundVia = (o: Pick<Opportunity, 'found_via'>) => FOUND_VIA[o.found_via] ?? 'Added'

function csvCell(value: string | number | null | undefined): string {
  const s = value === null || value === undefined ? '' : String(value)
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

const TYPE_NAME: Record<OpportunityKind, string> = { funding: 'Funding', pitch: 'Pitch competition', event: 'Event' }

/** A spreadsheet of the given cards. Starts with a BOM so Excel reads accents and dashes correctly. */
export function opportunitiesCsv(items: Opportunity[]): string {
  const header = [
    'Type', 'Status', 'Name', 'Run by', 'Amount, prize or cost', 'Deadline', 'Event day', 'Time', 'Region', 'Location',
    'Apply or register link', 'Summary', 'Who can apply or attend', 'Details', 'Found on', 'Picture', 'Picture credit',
  ]
  const rows = items.map((o) => [
    TYPE_NAME[o.kind] ?? 'Funding',
    STATUS_COPY[o.status].tab,
    o.title, o.organizer, o.amount, o.deadline, o.event_date, o.event_time, o.region, o.location,
    o.apply_url, o.summary, o.eligibility, o.details, o.source_url, o.image_url, o.image_credit,
  ])
  return '﻿' + [header, ...rows].map((r) => r.map(csvCell).join(',')).join('\r\n') + '\r\n'
}
