/** Scoop Radar, Ecosystem Map, Live Event Desk and the social pack: types and API calls. */
import { json, request } from './api'
import type { DraftJob, Tone } from './types'

// ---- Scoop Radar -------------------------------------------------------------------------------------------

export type SignalKind = 'form_d' | 'award'
export type SignalStatus = 'new' | 'drafted' | 'dismissed'

export interface SignalPerson {
  name: string
  roles: string[]
  note: string | null
}

export interface SignalMatch {
  kind: 'org' | 'story'
  name: string
  id?: number
  status?: string
  date?: string | null
  group?: string
  url?: string | null
}

export interface Signal {
  id: number
  kind: SignalKind
  company: string
  city: string | null
  state: string | null
  amount: number | null
  amount_text: string | null
  filed_on: string | null
  title: string
  url: string
  is_fund: boolean
  is_amendment: boolean
  details: {
    // Form D
    industry?: string | null
    securities?: string[]
    total_offering?: number | null
    total_sold?: number | null
    investors?: number | null
    first_sale?: string | null
    year_incorporated?: number | null
    people?: SignalPerson[]
    sector?: 'company' | 'fund' | 'real_estate'
    // Award
    agency?: string | null
    sub_agency?: string | null
    program?: string
    phase?: string | null
    description?: string
  } | null
  matched: SignalMatch[] | null
  status: SignalStatus
  article_id: number | null
  article_status: string | null
  created_at: string
}

export interface RadarCheck {
  at: string
  days: number
  states: string[]
  form_d_found: number
  awards_found: number
  added: number
  added_companies: number
  matched: number
  errors: string[]
}

export interface RadarSettings {
  states: string[]
  awards: boolean
}

export interface RadarList {
  items: Signal[]
  counts: Record<SignalStatus, number>
  last_check: RadarCheck | null
  settings: RadarSettings
}

export interface RadarQuery {
  status: SignalStatus | 'all'
  kind: SignalKind | 'all'
  state?: string
  q?: string
  funds?: boolean
  real_estate?: boolean
  matched_only?: boolean
}

const qs = (params: Record<string, string | number | boolean | undefined | null>) => {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '' && v !== false) p.set(k, String(v))
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const radarApi = {
  list: (q: RadarQuery) => request<RadarList>(`/api/radar${qs({ ...q })}`),
  check: (days?: number) => request<RadarCheck>('/api/radar/check', { method: 'POST', body: json({ days: days ?? null }) }),
  setStatus: (id: number, status: SignalStatus) => request<Signal>(`/api/radar/${id}`, { method: 'PATCH', body: json({ status }) }),
  saveSettings: (s: RadarSettings) => request<RadarSettings>('/api/radar/settings', { method: 'PUT', body: json(s) }),
  write: (ids: number[], tone: Tone, note: string | null) =>
    request<DraftJob>('/api/radar/stories', { method: 'POST', body: json({ ids, tone, note }) }),
}

export const STATE_NAME: Record<string, string> = { MD: 'Maryland', VA: 'Virginia', DC: 'Washington, D.C.', PA: 'Pennsylvania' }

// ---- Ecosystem Map -----------------------------------------------------------------------------------------

export type EntityKind = 'company' | 'person' | 'investor' | 'university' | 'government' | 'program' | 'organization' | 'event'

export interface GraphNode {
  id: number
  name: string
  kind: EntityKind
  mentions: number
  degree: number
  description: string | null
  location: string | null
}

export interface GraphLink {
  source: number
  target: number
  weight: number
  relation: string
}

export interface Graph {
  nodes: GraphNode[]
  links: GraphLink[]
  kinds: Partial<Record<EntityKind, number>>
  total_entities: number
}

export interface MapStatus {
  running: boolean
  step?: string
  done?: number
  total?: number
  added_entities?: number
  errors?: string[]
  error?: string | null
  started_at?: string
  finished_at?: string | null
  entities: number
  links: number
  stories_read: number
  records_read: number
}

export interface EntityConnection {
  id: number
  name: string
  kind: EntityKind
  relation: string
  outgoing: boolean
  evidence: string[]
  count: number
}

export interface TimelineEntry {
  title: string
  role: string | null
  date: string | null
  source_type: 'post' | 'article' | 'signal' | 'opportunity' | 'workspace'
  source_id: number
  url: string | null
  app: string | null
}

export interface EntityDetail {
  id: number
  name: string
  kind: EntityKind
  description: string | null
  location: string | null
  mentions: number
  aliases: string[]
  connections: EntityConnection[]
  timeline: TimelineEntry[]
}

export interface AskRecord {
  ref: string
  type: 'entity' | 'post' | 'signal' | 'listing' | 'draft'
  title: string
  url: string | null
  app: string | null
  date: string | null
  cited: boolean
}

export interface AskAnswer {
  answer: string
  follow_ups: string[]
  records: AskRecord[]
  model: string | null
}

export const mapApi = {
  graph: (p: { kinds?: string; q?: string; limit?: number }) => request<Graph>(`/api/ecosystem/graph${qs(p)}`),
  status: () => request<MapStatus>('/api/ecosystem/status'),
  build: (count: number, skip_events: boolean) => request<MapStatus>('/api/ecosystem/build', { method: 'POST', body: json({ count, skip_events }) }),
  entity: (id: number) => request<EntityDetail>(`/api/ecosystem/entities/${id}`),
  updateEntity: (id: number, body: Partial<{ name: string; kind: EntityKind; description: string; hidden: boolean }>) =>
    request<EntityDetail>(`/api/ecosystem/entities/${id}`, { method: 'PATCH', body: json(body) }),
  merge: (id: number, into_id: number) => request<EntityDetail>(`/api/ecosystem/entities/${id}/merge`, { method: 'POST', body: json({ into_id }) }),
  search: (q: string) => request<{ id: number; name: string; kind: EntityKind; mentions: number }[]>(`/api/ecosystem/search${qs({ q })}`),
  ask: (question: string) => request<AskAnswer>('/api/ecosystem/ask', { method: 'POST', body: json({ question }) }),
}

/** One colour per kind: picked to stay apart in light and dark themes. */
export const KIND_STYLE: Record<EntityKind, { label: string; plural: string; color: string }> = {
  company: { label: 'Company', plural: 'Companies', color: '#e0703f' },
  person: { label: 'Person', plural: 'People', color: '#3f8fd9' },
  investor: { label: 'Investor', plural: 'Investors', color: '#2fa36b' },
  university: { label: 'University', plural: 'Universities', color: '#8b62d9' },
  government: { label: 'Government', plural: 'Government', color: '#c9a227' },
  program: { label: 'Program', plural: 'Programs', color: '#d9488b' },
  organization: { label: 'Organization', plural: 'Organizations', color: '#5aa7a7' },
  event: { label: 'Event', plural: 'Events', color: '#9a8f7a' },
}

export const RELATION_WORDS: Record<string, [string, string]> = {
  // [this → other, other → this]
  funded: ['funded', 'funded by'],
  founded: ['founded', 'founded by'],
  leads: ['leads', 'led by'],
  works_at: ['works at', 'employs'],
  partners: ['partners with', 'partners with'],
  runs: ['runs', 'run by'],
  spoke_at: ['spoke at', 'had as speaker'],
  awarded: ['gave an award to', 'won an award from'],
  acquired: ['acquired', 'acquired by'],
  related: ['connected to', 'connected to'],
}

// ---- Live Event Desk ---------------------------------------------------------------------------------------

export type MomentKind = 'announcement' | 'number' | 'quote' | 'decision' | 'claim'

export interface Moment {
  id: string
  kind: MomentKind
  text: string
  speaker: string
  why: string
  score: number
  time: string
  starred: boolean
  check?: 'exact' | 'close' | 'not_found'
  created_at: string
}

export interface LiveState {
  item_id: number
  status: 'transcribing' | 'ready' | 'failed'
  parts_done: number
  words: number
  new_text: string
  text: string
  moments: Moment[]
  new_moments: Moment[]
  moments_error: string | null
  warning: string | null
  started_at: string | null
  ended_at: string | null
}

export interface LiveStory {
  job_id: number
  status: string
  article_id: number | null
  headline: string | null
  error: string | null
}

export const liveApi = {
  start: (wsId: number, body: { speakers?: boolean; language?: string | null; title?: string }) =>
    request<LiveState>(`/api/live/${wsId}/start`, { method: 'POST', body: json(body) }),
  state: (wsId: number, itemId: number) => request<LiveState>(`/api/live/${wsId}/items/${itemId}`),
  part: (wsId: number, itemId: number, body: { n: number; offset_seconds: number; mime_type: string; data_base64: string }) =>
    request<LiveState>(`/api/live/${wsId}/items/${itemId}/parts`, { method: 'POST', body: json(body) }),
  note: (wsId: number, itemId: number, text: string, at_seconds: number | null) =>
    request<LiveState>(`/api/live/${wsId}/items/${itemId}/notes`, { method: 'POST', body: json({ text, at_seconds }) }),
  star: (wsId: number, itemId: number, momentId: string, starred: boolean) =>
    request<Moment>(`/api/live/${wsId}/items/${itemId}/moments/${momentId}`, { method: 'PATCH', body: json({ starred }) }),
  finish: (wsId: number, itemId: number) => request<LiveState>(`/api/live/${wsId}/items/${itemId}/finish`, { method: 'POST' }),
  story: (wsId: number, itemId: number, tone: Tone, note: string | null) =>
    request<LiveStory>(`/api/live/${wsId}/items/${itemId}/story`, { method: 'POST', body: json({ tone, note }) }),
}

export const MOMENT_STYLE: Record<MomentKind, { label: string; color: string }> = {
  announcement: { label: 'Announcement', color: 'var(--c-accent)' },
  number: { label: 'Number', color: 'var(--c-info)' },
  quote: { label: 'Quote', color: 'var(--c-success)' },
  decision: { label: 'Decision', color: '#8b62d9' },
  claim: { label: 'Check this', color: 'var(--c-danger)' },
}

// ---- Social pack -------------------------------------------------------------------------------------------

export interface SocialCard {
  kind: 'hook' | 'fact' | 'number' | 'quote' | 'next'
  title: string
  text: string
  big: string
  credit: string
}

export interface SocialPack {
  linkedin: string
  x_thread: string[]
  newsletter: { headline: string; blurb: string }
  instagram_caption: string
  cards: SocialCard[]
  hashtags: string[]
  model?: string
  created_at?: string
  edited?: boolean
  /** The picture on the slides and share images: the draft's original photo or an AI-made one. */
  image?: SocialImage | null
}

export interface SocialImage {
  kind: 'original' | 'ai'
  url: string
  credit: string
}

export const socialApi = {
  get: (articleId: number) => request<SocialPack | null>(`/api/articles/${articleId}/social`),
  make: (articleId: number, note: string | null) => request<SocialPack>(`/api/articles/${articleId}/social`, { method: 'POST', body: json({ note }) }),
  save: (articleId: number, body: Partial<SocialPack>) => request<SocialPack>(`/api/articles/${articleId}/social`, { method: 'PATCH', body: json(body) }),
  setImage: (articleId: number, kind: SocialImage['kind']) => request<SocialPack>(`/api/articles/${articleId}/social/image`, { method: 'POST', body: json({ kind }) }),
  /** One of the draft's pictures as a file, so it can be drawn on a canvas and downloaded. */
  photo: (articleId: number, url: string) => request<Blob>(`/api/articles/${articleId}/social/photo?url=${encodeURIComponent(url)}`),
}
