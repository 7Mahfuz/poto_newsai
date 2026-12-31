import { host } from './format'
import type { StoryPicture } from './bodyImages'
import type { ImageCandidate } from './types'

const PROVIDER_LABEL: Record<string, string> = {
  pexels: 'Pexels',
  unsplash: 'Unsplash',
  wikimedia: 'Wikimedia',
  upload: 'Your upload',
  ai_generated: 'AI picture',
  listing: 'Organizer',
  published: 'Published photo',
}

/** The credit line for a picture. Drafts written before outlet credits said "reference only": name the site. */
export const creditOf = (c: ImageCandidate) =>
  c.provider === 'source' && (!c.credit || c.credit.startsWith('Source outlet image')) ? `Photo: ${host(c.link || c.url)}` : c.credit

/** A picture of the list as it goes into the story: with its credit as the caption. */
export const asPicture = (c: ImageCandidate): StoryPicture => {
  const credit = creditOf(c) || ''
  return { url: c.url, alt: c.alt || c.person || '', caption: c.person && !credit.includes(c.person) ? `${c.person}. ${credit}` : credit }
}

/** A few words for the thumbnail label: who the photo belongs to. */
export const shortCredit = (c: ImageCandidate) =>
  c.ai_generated ? 'AI picture' : c.ai_edited ? 'AI-edited' : c.outlet || (c.provider === 'source' ? host(c.link || c.url) : PROVIDER_LABEL[c.provider] || c.credit)

/** Whose photo it is, for sentences ("It belongs to …"). */
export const ownerOf = (c: ImageCandidate) => c.outlet || host(c.link || c.based_on || c.url)

/** Someone else's photo, and nobody has said yet that we may publish it. */
export const needsRights = (c: ImageCandidate) => !c.safe && !c.rights_confirmed

/** What kind of picture a candidate is, for its label in the picker. */
export function kindOf(c: ImageCandidate): string {
  if (c.text_added) return 'With text'
  if (c.provider === 'congress') return 'Official portrait'
  if (c.person) return 'Portrait'
  if (c.ai_edited) return 'AI remake'
  if (c.ai_generated) return 'AI picture'
  if (c.provider === 'card') return 'News card'
  if (c.provider === 'design') return 'Designed card'
  if (c.provider === 'source') return 'Story photo'
  if (c.provider === 'company') return 'Company photo'
  if (c.provider === 'coverage') return c.coverage_verdict === 'maybe' ? 'Other coverage?' : 'Other coverage'
  if (c.provider === 'link') return 'Added by link'
  if (c.provider === 'upload') return 'Upload'
  if (c.stock) return 'Stock photo'
  return 'Free photo'
}

/** Drag types: a thumbnail of the Images panel (its address), and a picture already in the story (its place). */
export const DRAG_PICTURE = 'application/x-newsai-picture'
export const DRAG_PLACED = 'application/x-newsai-placed'

export const IMAGE_TYPES = 'image/jpeg,image/png,image/webp,image/gif'
