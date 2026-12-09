/** Which social media site a link belongs to (LinkedIn, Facebook, Instagram). */

export type Platform = 'linkedin' | 'facebook' | 'instagram'

export const PLATFORM_LABEL: Record<Platform, string> = { linkedin: 'LinkedIn', facebook: 'Facebook', instagram: 'Instagram' }

const HOSTS: [Platform, string[]][] = [
  ['linkedin', ['linkedin.com', 'lnkd.in']],
  ['facebook', ['facebook.com', 'fb.com', 'fb.watch']],
  ['instagram', ['instagram.com']],
]

/** The social platform a link belongs to, or null for any other site. */
export function platformOf(url?: string | null): Platform | null {
  if (!url) return null
  let hostname: string
  try {
    hostname = new URL(url).hostname.toLowerCase()
  } catch {
    return null
  }
  for (const [platform, hosts] of HOSTS) if (hosts.some((h) => hostname === h || hostname.endsWith('.' + h))) return platform
  return null
}
