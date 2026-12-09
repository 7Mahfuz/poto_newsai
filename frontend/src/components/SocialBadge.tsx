/**
 * Marks a story or source that came from a social media post (LinkedIn, Facebook, Instagram), so editors can see
 * at a glance where it started and open the original post.
 */
import { clsx } from 'clsx'
import { Camera, ExternalLink } from 'lucide-react'
import { PLATFORM_LABEL, type Platform } from '../lib/social'
import { Tip } from './Tooltip'

/** The platform's small square mark, drawn in its own colour. */
export function SocialMark({ platform, className }: { platform: Platform; className?: string }) {
  const base = 'inline-grid shrink-0 place-items-center font-sans font-bold leading-none text-white'
  if (platform === 'linkedin')
    return <span aria-hidden className={clsx(base, 'size-4 rounded-[3px] bg-[#0A66C2] text-[0.5625rem] tracking-tight', className)}>in</span>
  if (platform === 'facebook')
    return <span aria-hidden className={clsx(base, 'size-4 rounded-full bg-[#1877F2] pt-px text-[0.6875rem]', className)}>f</span>
  return (
    <span aria-hidden className={clsx(base, 'size-4 rounded-[4px] bg-[linear-gradient(45deg,#F58529,#DD2A7B,#8134AF)]', className)}>
      <Camera className="size-2.5" strokeWidth={2.5} />
    </span>
  )
}

/**
 * "LinkedIn post" chip. With `href` it opens the original post. `solid` sits on photos (queue and desk cards).
 */
export function SocialBadge({ platform, href, solid = false, className }: { platform: Platform; href?: string; solid?: boolean; className?: string }) {
  const label = `${PLATFORM_LABEL[platform]} post`
  const chip = clsx(
    'inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-medium',
    solid ? 'bg-canvas/90 text-ink shadow-sm' : 'border border-line-soft bg-panel-2 text-ink',
    href && 'hover:border-line hover:text-accent',
    className,
  )
  const tip = {
    title: `From a ${PLATFORM_LABEL[platform]} post`,
    description: href
      ? `This story started from a post on ${PLATFORM_LABEL[platform]}. Open the original post to check it.`
      : `This story started from a post on ${PLATFORM_LABEL[platform]}.`,
  }
  return (
    <Tip tip={tip}>
      {href ? (
        <a href={href} target="_blank" rel="noreferrer" className={chip} onClick={(e) => e.stopPropagation()}>
          <SocialMark platform={platform} /> {label} <ExternalLink className="size-3 opacity-60" />
        </a>
      ) : (
        <span className={chip}>
          <SocialMark platform={platform} /> {label}
        </span>
      )}
    </Tip>
  )
}
