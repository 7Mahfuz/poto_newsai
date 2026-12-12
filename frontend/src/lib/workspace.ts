/** Editorial workspace and recordings inbox: types and API calls. */
import { json, request } from './api'
import type { Tone } from './types'

export type ItemKind = 'document' | 'image' | 'transcript' | 'note'

export interface Speaker {
  label: string
  name: string
  role: string
}

export interface SuggestedSpeaker extends Speaker {
  evidence: string
  confidence: 'high' | 'medium' | 'low'
}

export interface WorkspaceItem {
  id: number
  /** M-number the AI cites ("M3"). */
  n: number
  kind: ItemKind
  title: string
  filename: string | null
  mime_type: string | null
  size: number | null
  /** ready · transcribing (a long recording whose parts are still coming) · failed */
  status: 'ready' | 'transcribing' | 'failed'
  enabled: boolean
  chars: number
  words: number
  preview: string
  upload_url: string | null
  recording_id: number | null
  meta: {
    pages?: number
    slides?: number
    warning?: string
    read_by?: string
    file_size?: number
    parts_total?: number
    parts_done?: number
    duration_seconds?: number | null
    speakers?: boolean
    transcribed_with?: string[]
    from_inbox?: string
  }
  created_at: string
}

export interface WorkspaceItemFull extends WorkspaceItem {
  text: string
}

export interface Quote {
  text: string
  speaker: string
  role: string
  time: string
  material: string
  why: string
  /** exact = word for word in a transcript · close = most of it · not_found = check the recording */
  check: 'exact' | 'close' | 'not_found'
}

export interface WorkspaceMessage {
  id: number
  role: 'user' | 'assistant'
  kind: 'chat' | 'quotes' | 'speakers' | 'revision' | 'article' | 'note'
  content: string
  model: string | null
  article_id: number | null
  meta: {
    trimmed?: { material: string; title: string; kept_percent: number }[]
    quotes?: Quote[]
    before?: string
    after?: string
    headline?: string
  }
  created_at: string
}

export interface WorkspaceDraft {
  job_id: number
  /** waiting = the AI was rate-limited; it starts again by itself. */
  status: 'queued' | 'running' | 'waiting' | 'done' | 'failed'
  step: 'reading' | 'writing' | null
  error: string | null
  article_id: number | null
  headline: string | null
  article_status: 'draft' | 'approved' | 'published' | 'rejected' | null
  created_at: string
}

export interface WorkspaceSummary {
  id: number
  title: string
  event_title: string | null
  organization: string | null
  event_date: string | null
  location: string | null
  archived: boolean
  items: number
  messages: number
  updated_at: string
  created_at: string
}

export interface Workspace extends WorkspaceSummary {
  notes: string | null
  speakers: Speaker[]
  item_list: WorkspaceItem[]
  message_list: WorkspaceMessage[]
  drafts: WorkspaceDraft[]
}

export type WorkspaceInput = Partial<Pick<Workspace, 'title' | 'event_title' | 'organization' | 'event_date' | 'location' | 'notes' | 'archived'>>

export interface InboxRecording {
  id: number
  title: string
  source: 'api' | 'drive' | 'email'
  sender: string | null
  filename: string | null
  size: number | null
  status: 'queued' | 'transcribing' | 'done' | 'failed'
  step: string | null
  error: string | null
  words: number
  preview: string
  parts_done: number
  parts_total: number | null
  duration_seconds: number | null
  transcribed_with: string | null
  workspace_id: number | null
  item_id: number | null
  recorded_at: string | null
  received_at: string
}

export interface InboxCheck {
  drive: { enabled: boolean; added: number; error: string | null }
  email: { enabled: boolean; added: number; error: string | null }
  checked: boolean
}

export interface InboxList {
  items: InboxRecording[]
  drive_enabled: boolean
  email_enabled: boolean
  ffmpeg: boolean
  check: InboxCheck | null
}

export interface IngestKey {
  id: number
  name: string
  prefix: string
  active: boolean
  created_at: string
  last_used_at: string | null
}

const W = '/api/workspaces'

export const ws = {
  list: (params: { archived?: boolean; q?: string } = {}) => {
    const p = new URLSearchParams()
    if (params.archived) p.set('archived', 'true')
    if (params.q?.trim()) p.set('q', params.q.trim())
    const s = p.toString()
    return request<WorkspaceSummary[]>(`${W}${s ? `?${s}` : ''}`)
  },
  get: (id: number) => request<Workspace>(`${W}/${id}`),
  create: (body: WorkspaceInput) => request<Workspace>(W, { method: 'POST', body: json(body) }),
  update: (id: number, body: WorkspaceInput) => request<Workspace>(`${W}/${id}`, { method: 'PATCH', body: json(body) }),
  remove: (id: number) => request<void>(`${W}/${id}`, { method: 'DELETE' }),

  addFile: (id: number, filename: string, data_base64: string) =>
    request<WorkspaceItem>(`${W}/${id}/items/file`, { method: 'POST', body: json({ filename, data_base64 }) }),
  addText: (id: number, body: { title: string; text: string; kind: 'note' | 'transcript' | 'document' }) =>
    request<WorkspaceItem>(`${W}/${id}/items/text`, { method: 'POST', body: json(body) }),
  addSavedTranscript: (id: number, recording_id: number) =>
    request<WorkspaceItem>(`${W}/${id}/items/recording`, { method: 'POST', body: json({ recording_id }) }),
  item: (id: number, itemId: number) => request<WorkspaceItemFull>(`${W}/${id}/items/${itemId}`),
  updateItem: (id: number, itemId: number, body: { title?: string; enabled?: boolean; kind?: ItemKind; text?: string }) =>
    request<WorkspaceItem>(`${W}/${id}/items/${itemId}`, { method: 'PATCH', body: json(body) }),
  removeItem: (id: number, itemId: number) => request<void>(`${W}/${id}/items/${itemId}`, { method: 'DELETE' }),

  startMedia: (id: number, body: { filename: string; size: number; parts_total: number; duration_seconds: number | null; speakers: boolean }) =>
    request<WorkspaceItem>(`${W}/${id}/items/media`, { method: 'POST', body: json(body) }),
  sendPart: (id: number, itemId: number, body: { n: number; offset_seconds: number; mime_type: string; data_base64: string }, signal?: AbortSignal) =>
    request<WorkspaceItem>(`${W}/${id}/items/${itemId}/parts`, { method: 'POST', body: json(body), signal }),
  finishMedia: (id: number, itemId: number, stopped: boolean) =>
    request<WorkspaceItem>(`${W}/${id}/items/${itemId}/finish`, { method: 'POST', body: json({ stopped }) }),

  chat: (id: number, message: string) => request<WorkspaceMessage[]>(`${W}/${id}/chat`, { method: 'POST', body: json({ message }) }),
  clearChat: (id: number) => request<void>(`${W}/${id}/messages`, { method: 'DELETE' }),
  suggestSpeakers: (id: number) => request<{ speakers: SuggestedSpeaker[]; model: string }>(`${W}/${id}/speakers/suggest`, { method: 'POST' }),
  saveSpeakers: (id: number, speakers: Speaker[]) => request<Speaker[]>(`${W}/${id}/speakers`, { method: 'PUT', body: json({ speakers }) }),
  applySpeakers: (id: number) => request<{ changed: number }>(`${W}/${id}/speakers/apply`, { method: 'POST' }),
  quotes: (id: number, focus: string) => request<WorkspaceMessage>(`${W}/${id}/quotes`, { method: 'POST', body: json({ focus: focus || null }) }),
  writeArticle: (id: number, body: { note: string | null; tone: Tone }) =>
    request<WorkspaceDraft>(`${W}/${id}/articles`, { method: 'POST', body: json(body) }),
  revise: (id: number, articleId: number, instruction: string) =>
    request<WorkspaceMessage>(`${W}/${id}/drafts/${articleId}/revise`, { method: 'POST', body: json({ instruction }) }),
  restore: (id: number, messageId: number) => request<{ article_id: number }>(`${W}/${id}/messages/${messageId}/restore`, { method: 'POST' }),

  inbox: (check: boolean, showFiled = false) =>
    request<InboxList>(`/api/inbox?check=${check ? 'true' : 'false'}${showFiled ? '&show_filed=true' : ''}`),
  inboxItem: (id: number) => request<InboxRecording & { text: string }>(`/api/inbox/${id}`),
  checkInbox: () => request<InboxCheck>('/api/inbox/check', { method: 'POST' }),
  retryInbox: (id: number) => request<InboxRecording>(`/api/inbox/${id}/retry`, { method: 'POST' }),
  moveInbox: (id: number, body: { workspace_id?: number; new_workspace_title?: string }) =>
    request<{ workspace_id: number; item_id: number }>(`/api/inbox/${id}/move`, { method: 'POST', body: json(body) }),
  removeInbox: (id: number) => request<void>(`/api/inbox/${id}`, { method: 'DELETE' }),
  keys: () => request<IngestKey[]>('/api/inbox/tokens'),
  createKey: (name: string) => request<IngestKey & { token: string }>('/api/inbox/tokens', { method: 'POST', body: json({ name }) }),
  revokeKey: (id: number) => request<void>(`/api/inbox/tokens/${id}`, { method: 'DELETE' }),
}

export const API_BASE = ((import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? '') || window.location.origin

/** Files the AI can read as documents or pictures (everything else that is audio or video is transcribed). */
export const DOC_EXTS = ['pdf', 'docx', 'pptx', 'xlsx', 'csv', 'txt', 'md', 'vtt', 'srt', 'html', 'htm', 'jpg', 'jpeg', 'png', 'webp', 'gif', 'heic', 'heif']
export const MEDIA_EXTS = ['mp3', 'm4a', 'mp4', 'wav', 'webm', 'ogg', 'oga', 'opus', 'aac', 'flac', 'mpeg', 'mpga', 'mov', 'm4v', 'mkv', '3gp', 'wma', 'amr']
export const ACCEPT = [...DOC_EXTS, ...MEDIA_EXTS].map((e) => `.${e}`).join(',') + ',audio/*,video/*'

export const extOf = (name: string) => (name.includes('.') ? name.split('.').pop()!.toLowerCase() : '')
export const isMediaFile = (f: { name: string; type: string }) => MEDIA_EXTS.includes(extOf(f.name)) || /^(audio|video)\//.test(f.type)

export const KIND_LABEL: Record<ItemKind, string> = { document: 'Document', image: 'Picture', transcript: 'Transcript', note: 'Note' }

export function bytes(n: number | null | undefined): string {
  if (!n) return ''
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(n < 10 * 1024 * 1024 ? 1 : 0)} MB`
  return `${(n / 1024 / 1024 / 1024).toFixed(1)} GB`
}
