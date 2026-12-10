/**
 * Marks a story or source that came from a social media post (LinkedIn, Facebook, Instagram), so editors can see
 * at a glance where it started and open the original post.
 */
import { clsx } from 'clsx'
import { Camera, ExternalLink, Globe } from 'lucide-react'
import { PLATFORM_LABEL, type Platform } from '../lib/social'
import type { SocialPostLink } from '../lib/types'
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

/** The website's mark: a globe, in the same small square as the platform marks. */
export function WebsiteMark({ className }: { className?: string }) {
  return (
    <span aria-hidden className={clsx('inline-grid size-4 shrink-0 place-items-center rounded-[3px] bg-emerald-600 text-white', className)}>
      <Globe className="size-2.5" strokeWidth={2.5} />
    </span>
  )
}

/** "Website" chip: the story was found on an organization's website (or a news site), not only on social media. */
export function WebsiteBadge({ alsoOn = [], href, solid = false, className }: { alsoOn?: Platform[]; href?: string; solid?: boolean; className?: string }) {
  const chip = clsx(
    'inline-flex items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[0.6875rem] font-medium',
    solid ? 'bg-canvas/90 text-ink shadow-sm' : 'border border-line-soft bg-panel-2 text-ink',
    href && 'hover:border-line hover:text-accent',
    className,
  )
  const also = alsoOn.map((p) => PLATFORM_LABEL[p]).join(' and ')
  const tip = also
    ? { title: `On the website and ${also}`, description: `The same story was found on a website and in a ${also} post, and they were checked to be one story. Both are used to write it.` }
    : { title: 'From a website', description: "This story was found on a website (the organization's own news or a news site)." }
  if (href) tip.description += ' Click to open the website page.'
  return (
    <Tip tip={tip}>
      {href ? (
        <a href={href} target="_blank" rel="noreferrer" className={chip} onClick={(e) => e.stopPropagation()}>
          <WebsiteMark /> Website <ExternalLink className="size-3 opacity-60" />
        </a>
      ) : (
        <span className={chip}>
          <WebsiteMark /> Website
        </span>
      )}
    </Tip>
  )
}

/** Every place a story was found, as chips: Website, then each social platform. Nothing when neither is known. */
export function SourceBadges({ websiteUrl, posts, solid = false, className }: { websiteUrl?: string | null; posts: SocialPostLink[]; solid?: boolean; className?: string }) {
  const platforms = [...new Set(posts.map((p) => p.platform))]
  if (!websiteUrl && !platforms.length) return null
  return (
    <div className={clsx('flex flex-wrap justify-end gap-1', className)}>
      {websiteUrl && <WebsiteBadge alsoOn={platforms} solid={solid} />}
      {platforms.map((p) => <SocialBadge key={p} platform={p} solid={solid} />)}
    </div>
  )
}
