/**
 * What a draft is about (News / Event / Funding / Pitch competition), and the dates and links an editor needs
 * to check it: deadlines, event days, how to apply or register.
 */
import { clsx } from 'clsx'
import { CalendarClock, CalendarDays, ExternalLink, HandHeart, Send, Ticket, Users, Vote } from 'lucide-react'
import { daysUntil, keyDateText, LINK_KIND_LABEL, storyTypeMeta } from '../lib/storyTypes'
import type { KeyDate, SourceLink, StoryType } from '../lib/types'
import { Tip } from './Tooltip'

/** The type chip. `solid` sits on photos (queue and desk cards). */
export function StoryTypeBadge({ type, solid = false, className }: { type: StoryType | string | null | undefined; solid?: boolean; className?: string }) {
  const m = storyTypeMeta(type)
  return (
    <Tip tip={{ title: m.label, description: m.desc }}>
      <span
        className={clsx(
          'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-semibold whitespace-nowrap',
          solid ? clsx(m.solid, 'shadow-sm') : clsx('border', m.chip),
          className,
        )}
      >
        <m.icon className="size-3" strokeWidth={2.25} /> {m.label}
      </span>
    </Tip>
  )
}

export function KeyDateChip({ d, compact = false }: { d: KeyDate; compact?: boolean }) {
  const left = daysUntil(d)
  const passed = left < 0
  const soon = !passed && left <= 7
  const Icon = d.kind === 'deadline' ? CalendarClock : CalendarDays
  const when = left === 0 ? 'today' : left === 1 ? 'tomorrow' : passed ? 'passed' : `in ${left} days`
  return (
    <Tip tip={{ title: `${d.label}: ${keyDateText(d)}`, description: `${d.what}. ${passed ? 'This date has passed: check the story still makes sense.' : `That is ${when}.`}` }}>
      <span
        className={clsx(
          'inline-flex items-center gap-1 whitespace-nowrap',
          passed ? 'text-danger line-through decoration-1' : soon ? 'text-warning' : undefined,
        )}
      >
        <Icon className="size-3" /> {d.label} {keyDateText(d)}
        {!compact && <span className="text-faint no-underline">· {when}</span>}
      </span>
    </Tip>
  )
}

const LINK_ICON = { apply: Send, register: Ticket, donate: HandHeart, volunteer: Users, participate: Vote } as const

/**
 * An apply / register / donate / volunteer / take-part button. It opens in a new tab without following the card it sits in (a button, not a
 * nested link, so it works inside a clickable card).
 */
export function ActionLinkButton({ link, size = 'sm', className }: { link: SourceLink; size?: 'sm' | 'md'; className?: string }) {
  const Icon = LINK_ICON[link.kind as keyof typeof LINK_ICON] ?? ExternalLink
  const label = LINK_KIND_LABEL[link.kind]
  return (
    <Tip tip={{ title: `${label} link`, description: `${link.text ? `“${link.text}” · ` : ''}${link.url}` }}>
      <button
        type="button"
        onClick={(e) => {
          e.preventDefault()
          e.stopPropagation()
          window.open(link.url, '_blank', 'noopener,noreferrer')
        }}
        className={clsx(
          'inline-flex items-center gap-1 rounded-md border border-accent/40 bg-accent/10 font-medium text-ink hover:border-accent hover:bg-accent/20',
          size === 'sm' ? 'px-1.5 py-0.5 text-[0.6875rem]' : 'px-2.5 py-1 text-xs',
          className,
        )}
      >
        <Icon className={size === 'sm' ? 'size-3' : 'size-3.5'} /> {label}
      </button>
    </Tip>
  )
}
