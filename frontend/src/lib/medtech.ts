/** Maryland MedTech: the Who's Who people, their organizations and social pages. Types and API calls. */
import { json, request } from './api'
import type { ArticleStatus, NewsStream } from './types'

export type LinkPlatform =
  | 'linkedin' | 'x' | 'facebook' | 'instagram' | 'youtube' | 'tiktok' | 'threads' | 'bluesky' | 'vimeo' | 'medium' | 'flickr' | 'github'
  | 'website' | 'bio' | 'news' | 'feed'

/** What an editor says a link is when it isn't a social page (those are recognized by their address). */
export type LinkKind = 'website' | 'news' | 'feed'

export interface MedtechLink {
  id: number
  platform: LinkPlatform
  url: string
  found_on: 'directory' | 'website' | 'linkedin' | 'search' | 'editor'
  evidence: string | null
  /** check: found by name, an editor confirms it is the right one */
  status: 'ok' | 'check' | 'removed'
}

export interface MedtechJob {
  title: string | null
  company: string | null
  company_linkedin: string | null
  start: string | null
  end?: string | null
  location?: string | null
  description?: string | null
}

export interface MedtechPerson {
  id: number
  name: string
  credentials: string | null
  section: string
  role: string | null
  known_for: string | null
  photo: string | null
  org_id: number | null
  listed: boolean
  headline: string | null
  location: string | null
  followers: number | null
  current: MedtechJob[]
  profile_read_at: string | null
  profile_error: string | null
  added_by: 'directory' | 'editor'
  links: MedtechLink[]
}

type Titled = { title: string; issuedBy?: string; issuedAt?: string; publishedAt?: string; link?: string; number?: string }

export interface MedtechPersonDetail extends MedtechPerson {
  about: string | null
  profile: {
    experience: MedtechJob[]
    education: { school: string | null; degree: string | null; field: string | null; period: string | null }[]
    skills: string[]
    honors: Titled[]
    certifications: Titled[]
    publications: Titled[]
    patents: Titled[]
    volunteering: { title: string; org: string | null }[]
  } | null
}

export interface MedtechOrg {
  id: number
  name: string
  website: string | null
  site_name: string | null
  site_is_other: boolean
  description: string | null
  logo_url: string | null
  site_read_at: string | null
  site_error: string | null
  added_by: 'directory' | 'editor'
  links: MedtechLink[]
}

export interface MedtechStatus {
  running: boolean
  step?: string
  done?: number
  total?: number
  result?: { new_people?: number; new_orgs?: number; no_longer_listed?: number; profiles?: number; org_links?: number; people_links?: number } | null
  errors?: string[]
  error?: string | null
  finished_at?: string | null
  waiting: { profiles: number; sites: number; accounts: number; cost_usd: number }
}

export interface MedtechOverview {
  source_url: string
  sections: { key: string; title: string; note: string | null }[]
  people: MedtechPerson[]
  orgs: MedtechOrg[]
  status: MedtechStatus
}

/** A story written from a leader's or organization's own pages. */
export interface MedtechStory {
  id: number
  headline: string
  status: ArticleStatus
  /** A draft somebody opened. */
  checked: boolean
  stream: NewsStream
  created_at: string
}

export interface PersonInput {
  name: string
  role: string
  known_for: string
  section: string | null
  new_section: string | null
  org_id: number | null
  new_org: string | null
  new_org_website: string | null
  photo_id?: string
  linkedin?: string
}

export interface OrgInput {
  name: string
  website?: string
  description?: string
}

export const PLATFORM_NAME: Record<LinkPlatform, string> = {
  linkedin: 'LinkedIn', x: 'X (Twitter)', facebook: 'Facebook', instagram: 'Instagram', youtube: 'YouTube', tiktok: 'TikTok', threads: 'Threads',
  bluesky: 'Bluesky', vimeo: 'Vimeo', medium: 'Medium', flickr: 'Flickr', github: 'GitHub', website: 'Website', bio: 'Biography', news: 'News page',
  feed: 'News feed (RSS)',
}

export const FOUND_ON: Record<MedtechLink['found_on'], string> = {
  directory: "Listed in the Who's Who",
  website: "Linked on the organization's website",
  linkedin: "From a person's LinkedIn work history",
  search: 'Found by web search',
  editor: 'Added by an editor',
}

export const medtechApi = {
  overview: () => request<MedtechOverview>('/api/medtech'),
  status: () => request<MedtechStatus>('/api/medtech/status'),
  /** "medtech-person-3" or "medtech-org-5" -> its stories, newest first. Missing: none. */
  news: () => request<Record<string, MedtechStory[]>>('/api/medtech/news'),
  collect: () => request<MedtechStatus>('/api/medtech/collect', { method: 'POST' }),
  person: (id: number) => request<MedtechPersonDetail>(`/api/medtech/people/${id}`),
  addPerson: (body: PersonInput) => request<MedtechPersonDetail>('/api/medtech/people', { method: 'POST', body: json(body) }),
  editPerson: (id: number, body: PersonInput) => request<MedtechPersonDetail>(`/api/medtech/people/${id}`, { method: 'PATCH', body: json(body) }),
  addOrg: (body: OrgInput) => request<{ id: number }>('/api/medtech/orgs', { method: 'POST', body: json(body) }),
  editOrg: (id: number, body: OrgInput) => request<{ id: number }>(`/api/medtech/orgs/${id}`, { method: 'PATCH', body: json(body) }),
  remove: (kind: 'people' | 'orgs', id: number) => request<void>(`/api/medtech/${kind}/${id}`, { method: 'DELETE' }),
  read: (kind: 'people' | 'orgs', id: number) => request<MedtechStatus>(`/api/medtech/${kind}/${id}/read`, { method: 'POST' }),
  addLink: (body: { url: string; kind?: LinkKind; person_id?: number; org_id?: number }) => request<MedtechLink>('/api/medtech/links', { method: 'POST', body: json(body) }),
  editLink: (id: number, body: { url: string; kind: LinkKind }) => request<MedtechLink>(`/api/medtech/links/${id}`, { method: 'PUT', body: json(body) }),
  setLink: (id: number, status: MedtechLink['status']) => request<MedtechLink>(`/api/medtech/links/${id}`, { method: 'PATCH', body: json({ status }) }),
}
