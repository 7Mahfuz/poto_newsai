import { checkHealth } from '../components/wakeup/wakeupModel'
import type {
  ClaudeFeature,
  ClaudeStatus,
  PicturePrompt,
  AiModelTest,
  AiModelTiers,
  AppConfig,
  ArticleDetail,
  ArticlePatch,
  ArticleList,
  ComposePickedInput,
  DraftJob,
  DiscoverResult,
  DeskDay,
  NewsStream,
  DeskRefresh,
  BriefState,
  DeskSettings,
  NewsOrg,
  OrgDrafts,
  AiTier,
  WebSearchList,
  WebSearchTest,
  RefreshMode,
  SocialPlatform,
  ApifySummary,
  ApifyToken,
  SocialRun,
  SocialStatus,
  DeskItem,
  DeskSection,
  P24Category,
  Cluster,
  Opportunity,
  OpportunityInput,
  OpportunityKind,
  OpportunityList,
  OpportunityPreview,
  WriteStoryInput,
  Correction,
  Dashboard,
  Prompt,
  RawArticleDetail,
  ReadArticle,
  ScanResult,
  OrgInput,
  RecheckResult,
  SheetImportResult,
  SourceListOrg,
  HeadlineIdea,
  MagazineOptions,
  CoverAIResult,
  CoverGallery,
  MagazinePostPage,
  MagazineTaxonomy,
  PolishAction,
  Recording,
  RecordingOrigin,
  RecordingSummary,
  ReviewAction,
  Run,
  Source,
  SourceInput,
  SourceList,
  TranscriptDraftInput,
  TranscriptEdit,
  UploadedImage,
  SourceTest,
  Tone,
  Me,
  User,
  UserInput,
  StoryViews,
} from './types'

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, '') ?? ''
const TOKEN_KEY = 'newsai.token'

/** Pictures stored by the API (uploads, AI pictures) may be saved as "/api/uploads/…": load them from the API. */
export const mediaUrl = (src: string | undefined | null) => (src && src.startsWith('/api/') ? `${BASE}${src}` : src ?? undefined)

export class ApiError extends Error {
  status: number
  /** Extra details the server sent with the error (e.g. the draft that already exists). */
  data: Record<string, unknown> | null
  constructor(status: number, message: string, data: Record<string, unknown> | null = null) {
    super(message)
    this.status = status
    this.data = data
  }
}

function readToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export const auth = {
  token: readToken(),
  set(token: string | null) {
    this.token = token
    try {
      if (token) localStorage.setItem(TOKEN_KEY, token)
      else localStorage.removeItem(TOKEN_KEY)
    } catch {
      /* storage unavailable: keep the token in memory for this tab */
    }
  },
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body && !headers.has('content-type')) headers.set('content-type', 'application/json')
  if (auth.token) headers.set('authorization', `Bearer ${auth.token}`)
  const res = await fetch(`${BASE}${path}`, { ...init, headers })
  if (res.status === 401 && path !== '/api/auth/login') {
    auth.set(null)
    window.dispatchEvent(new Event('newsai:logout'))
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    let data: Record<string, unknown> | null = null
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') message = body.detail
      else if (Array.isArray(body.detail)) message = body.detail.map((d: { msg: string }) => d.msg).join('; ')
      else if (body.detail && typeof body.detail === 'object') {
        data = body.detail
        if (typeof body.detail.message === 'string') message = body.detail.message
      }
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message, data)
  }
  if (res.status === 204) return undefined as T
  const type = res.headers.get('content-type') ?? ''
  if (type.includes('application/pdf') || type.includes('officedocument') || type.startsWith('image/')) return res.blob() as Promise<T>
  return (type.includes('application/json') ? res.json() : res.text()) as Promise<T>
}

export const json = (body: unknown) => JSON.stringify(body)
const qs = (params: Record<string, string | number | string[] | undefined | null>) => {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (Array.isArray(v)) for (const x of v) p.append(k, x)
    else if (v !== undefined && v !== null && v !== '') p.set(k, String(v))
  }
  const s = p.toString()
  return s ? `?${s}` : ''
}

export const api = {
  health: (signal?: AbortSignal) => checkHealth(BASE, signal),

  login: (email: string, password: string) =>
    request<{ token: string; email: string }>('/api/auth/login', { method: 'POST', body: json({ email, password }) }),
  /** What the sign-in page can offer: `email` when the server can send password links. */
  authOptions: () => request<{ email: boolean }>('/api/auth/options'),
  forgotPassword: (email: string) => request<{ ok: boolean }>('/api/auth/forgot', { method: 'POST', body: json({ email }) }),
  setPassword: (token: string, new_password: string) =>
    request<{ token: string; email: string }>('/api/auth/set-password', { method: 'POST', body: json({ token, new_password }) }),
  emailLink: (id: number) => request<void>(`/api/users/${id}/email-link`, { method: 'POST' }),
  me: () => request<Me>('/api/auth/me'),
  /** Change your own password: every device is signed out, and this one gets a new token. */
  changePassword: (current_password: string, new_password: string) =>
    request<{ token: string; email: string }>('/api/auth/password', { method: 'POST', body: json({ current_password, new_password }) }),
  users: () => request<User[]>('/api/users'),
  addUser: (body: UserInput) => request<User>('/api/users', { method: 'POST', body: json(body) }),
  updateUser: (id: number, body: Partial<UserInput> & { active?: boolean }) =>
    request<User>(`/api/users/${id}`, { method: 'PATCH', body: json(body) }),
  deleteUser: (id: number) => request<void>(`/api/users/${id}`, { method: 'DELETE' }),

  dashboard: () => request<Dashboard>('/api/dashboard'),

  sources: () => request<Source[]>('/api/sources'),
  suggestedSources: () => request<SourceInput[]>('/api/sources/suggested'),
  potomac24Sources: () => request<SourceList>('/api/sources/potomac24'),
  scanPotomac24: (orgIds?: string[], group: 'core' | 'companies' | 'all' = 'core') =>
    request<ScanResult>('/api/sources/potomac24/scan', { method: 'POST', body: json({ org_ids: orgIds ?? null, group }) }),
  /** The last saved scan of the list (null if never scanned). Reads no feeds. */
  savedPotomac24Scan: (group: 'core' | 'companies' | 'all' = 'core') =>
    request<ScanResult | null>(`/api/sources/potomac24/scan${qs({ group })}`),
  recheckPotomac24: () => request<RecheckResult>('/api/sources/potomac24/recheck', { method: 'POST' }),
  createOrg: (body: OrgInput) => request<SourceListOrg>('/api/sources/potomac24/orgs', { method: 'POST', body: json(body) }),
  updateOrg: (id: string, body: Partial<OrgInput>) =>
    request<SourceListOrg>(`/api/sources/potomac24/orgs/${encodeURIComponent(id)}`, { method: 'PATCH', body: json(body) }),
  deleteOrg: (id: string) => request<void>(`/api/sources/potomac24/orgs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  importPotomac24: (filename: string, data_base64: string) =>
    request<SheetImportResult>('/api/sources/potomac24/import', { method: 'POST', body: json({ filename, data_base64 }) }),
  resetPotomac24: () => request<void>('/api/sources/potomac24/reset', { method: 'POST' }),
  scanSources: (scope: 'saved' | 'suggested') =>
    request<ScanResult>('/api/sources/scan', { method: 'POST', body: json({ scope }) }),
  /** The last saved scan of your sources or the free feeds (null if never scanned). Reads no feeds. */
  savedSourceScan: (scope: 'saved' | 'suggested') => request<ScanResult | null>(`/api/sources/scan${qs({ scope })}`),
  readArticle: (url: string) => request<ReadArticle>('/api/sources/read', { method: 'POST', body: json({ url }) }),
  createSource: (body: SourceInput) => request<Source>('/api/sources', { method: 'POST', body: json(body) }),
  updateSource: (id: number, body: Partial<SourceInput>) =>
    request<Source>(`/api/sources/${id}`, { method: 'PATCH', body: json(body) }),
  deleteSource: (id: number) => request<void>(`/api/sources/${id}`, { method: 'DELETE' }),
  testSource: (body: Pick<SourceInput, 'type' | 'url' | 'selectors'>) =>
    request<SourceTest>('/api/sources/test', { method: 'POST', body: json(body) }),

  uploadImage: (filename: string, data_base64: string) =>
    request<UploadedImage>('/api/uploads', { method: 'POST', body: json({ filename, data_base64 }) }),

  magazineTaxonomy: () => request<MagazineTaxonomy>('/api/magazine/taxonomy'),
  magazinePosts: (params: { after?: string; before?: string; categories?: string; tags?: string; q?: string; page?: number; per_page?: number }) =>
    request<MagazinePostPage>(`/api/magazine/posts${qs(params)}`),
  magazineHtml: (body: MagazineOptions) =>
    request<string>('/api/magazine/export?format=html', { method: 'POST', body: json(body) }),
  magazineFile: (body: MagazineOptions, format: 'pdf' | 'docx') =>
    request<Blob>(`/api/magazine/export?format=${format}`, { method: 'POST', body: json(body) }),
  magazineCovers: (body: MagazineOptions) => request<CoverGallery>('/api/magazine/covers', { method: 'POST', body: json(body) }),
  magazineCoverAI: (options: MagazineOptions, instruction: string) =>
    request<CoverAIResult>('/api/magazine/cover/ai', { method: 'POST', body: json({ options, instruction }) }),
  /** A new AI cover photo (portrait, up to a minute). Empty description: the AI pictures the issue's theme. */
  magazineCoverPhotoAI: (options: MagazineOptions, description: string, image_text?: string) =>
    request<{ id: string; url: string; description: string }>('/api/magazine/cover/photo-ai', { method: 'POST', body: json({ options, description, image_text }) }),
  magazineCleanCover: (html: string) => request<{ html: string }>('/api/magazine/cover/clean', { method: 'POST', body: json({ html }) }),

  opportunities: (kind: OpportunityKind) => request<OpportunityList>(`/api/opportunities${qs({ kind })}`),
  previewOpportunity: (url: string, kind: OpportunityKind) =>
    request<OpportunityPreview>('/api/opportunities/preview', { method: 'POST', body: json({ url, kind }) }),
  createOpportunity: (body: OpportunityInput) =>
    request<Opportunity>('/api/opportunities', { method: 'POST', body: json(body) }),
  updateOpportunity: (id: number, body: Partial<OpportunityInput>) =>
    request<Opportunity>(`/api/opportunities/${id}`, { method: 'PATCH', body: json(body) }),
  deleteOpportunity: (id: number) => request<void>(`/api/opportunities/${id}`, { method: 'DELETE' }),
  discoverOpportunities: (kind: OpportunityKind) =>
    request<DiscoverResult>('/api/opportunities/discover', { method: 'POST', body: json({ kind }) }),
  writeOpportunityStory: (body: WriteStoryInput) =>
    request<DraftJob>('/api/opportunities/write-story', { method: 'POST', body: json(body) }),
  transcriptFromDocx: (filename: string, data_base64: string) =>
    request<{ text: string }>('/api/transcripts/text', { method: 'POST', body: json({ filename, data_base64 }) }),
  draftFromTranscript: (body: TranscriptDraftInput) =>
    request<ArticleDetail>('/api/transcripts/draft', { method: 'POST', body: json(body) }),

  transcribeAudio: (body: { filename: string; mime_type: string; data_base64: string; language?: string | null }, signal?: AbortSignal) =>
    request<Pick<TranscriptEdit, 'text' | 'corrections'> & { model: string }>('/api/recordings/transcribe', { method: 'POST', body: json(body), signal }),
  polishTranscript: (text: string) => request<TranscriptEdit>('/api/recordings/polish', { method: 'POST', body: json({ text }) }),
  reviseTranscript: (text: string, instruction: string) =>
    request<TranscriptEdit>('/api/recordings/revise', { method: 'POST', body: json({ text, instruction }) }),
  corrections: () => request<Correction[]>('/api/recordings/corrections'),
  saveCorrections: (items: Correction[]) => request<Correction[]>('/api/recordings/corrections', { method: 'PUT', body: json({ items }) }),
  applyCorrections: (text: string) => request<TranscriptEdit>('/api/recordings/corrections/apply', { method: 'POST', body: json({ text }) }),
  recordings: () => request<RecordingSummary[]>('/api/recordings'),
  recording: (id: number) => request<Recording>(`/api/recordings/${id}`),
  createRecording: (body: { title: string; body: string; origin: RecordingOrigin; duration_seconds: number | null }) =>
    request<Recording>('/api/recordings', { method: 'POST', body: json(body) }),
  updateRecording: (id: number, body: { title?: string; body?: string; duration_seconds?: number | null }) =>
    request<Recording>(`/api/recordings/${id}`, { method: 'PATCH', body: json(body) }),
  deleteRecording: (id: number) => request<void>(`/api/recordings/${id}`, { method: 'DELETE' }),

  articles: (params: { status?: string; checked?: 'yes' | 'no'; q?: string; category?: string; story_type?: string; date_from?: string; date_to?: string; hide?: string[]; org?: string[]; page?: number; size?: number; stream?: NewsStream; region?: string; needs?: string; sort?: 'source' | 'written' }) =>
    request<ArticleList>(`/api/articles${qs(params)}`),
  article: (id: number) => request<ArticleDetail>(`/api/articles/${id}`),
  /** Record that this person opened the story; gives who opened it. */
  openedStory: (id: number) => request<StoryViews>(`/api/articles/${id}/views`, { method: 'POST' }),
  storyViews: (id: number) => request<StoryViews>(`/api/articles/${id}/views`),
  uncheckStory: (id: number) => request<StoryViews>(`/api/articles/${id}/uncheck`, { method: 'POST' }),
  /** Read the source pages again and show their other photos under the main picture. */
  sourcePhotos: (id: number) => request<ArticleDetail>(`/api/articles/${id}/images/source`, { method: 'POST' }),
  findLinks: (id: number) => request<ArticleDetail>(`/api/articles/${id}/links`, { method: 'POST' }),
  /** Add or refresh the "How to get involved" box (apply / register / donate / volunteer / take-part links) at the end of the story. */
  putActionBox: (id: number) => request<ArticleDetail>(`/api/articles/${id}/action-box`, { method: 'POST' }),
  updateArticle: (id: number, body: ArticlePatch) =>
    request<ArticleDetail>(`/api/articles/${id}`, { method: 'PATCH', body: json(body) }),
  review: (id: number, action: ReviewAction, opts: { notes?: string; override?: boolean } = {}) =>
    request<ArticleDetail>(`/api/articles/${id}/review`, { method: 'POST', body: json({ action, ...opts }) }),
  recheck: (id: number) => request<ArticleDetail>(`/api/articles/${id}/recheck`, { method: 'POST' }),
  webCheck: (id: number, query?: string, providers?: string[]) =>
    request<ArticleDetail>(`/api/articles/${id}/web-check`, {
      method: 'POST',
      body: json({ query: query?.trim() || null, providers: providers?.length ? providers : null }),
    }),
  google: (id: number, query?: string) =>
    request<ArticleDetail>(`/api/articles/${id}/google`, { method: 'POST', body: json({ query: query?.trim() || null }) }),
  addSource: (id: number, url: string, title?: string) =>
    request<ArticleDetail>(`/api/articles/${id}/sources`, { method: 'POST', body: json({ url, title: title || null }) }),
  redrawCard: (id: number) => request<ArticleDetail>(`/api/articles/${id}/images/card`, { method: 'POST' }),
  imageFromLink: (id: number, url: string, credit?: string) =>
    request<ArticleDetail>(`/api/articles/${id}/images/link`, { method: 'POST', body: json({ url, credit: credit || null }) }),
  webSearchProviders: () => request<WebSearchList>('/api/settings/web-search'),
  saveWebSearch: (order: string[], on: Record<string, boolean>) =>
    request<WebSearchList>('/api/settings/web-search', { method: 'PUT', body: json({ order, on }) }),
  resetWebSearch: () => request<WebSearchList>('/api/settings/web-search/reset', { method: 'POST' }),
  aiOrder: () => request<{ tiers: AiTier[] }>('/api/settings/ai-order'),
  saveAiOrder: (tier: string, order: string[], off: string[]) =>
    request<{ tiers: AiTier[] }>(`/api/settings/ai-order/${tier}`, { method: 'PUT', body: json({ order, off }) }),
  resetAiOrder: (tier: string) => request<{ tiers: AiTier[] }>(`/api/settings/ai-order/${tier}/reset`, { method: 'POST' }),
  aiModels: () => request<AiModelTiers>('/api/settings/ai-models'),
  saveAiModels: (tier: string, provider: string, order: string[], off: string[]) =>
    request<AiModelTiers>(`/api/settings/ai-models/${tier}/${provider}`, { method: 'PUT', body: json({ order, off }) }),
  resetAiModels: (tier: string, provider: string) =>
    request<AiModelTiers>(`/api/settings/ai-models/${tier}/${provider}/reset`, { method: 'POST' }),
  testAiModel: (provider: string, model: string) =>
    request<AiModelTest>('/api/settings/ai-models/test', { method: 'POST', body: json({ provider, model }) }),
  webSearchTest: (query: string, provider?: string) =>
    request<WebSearchTest>('/api/settings/web-search/test', { method: 'POST', body: JSON.stringify({ query, provider: provider || null }) }),
  /** Rewrite with AI. `min_words` / `max_words`: the body's length. `use_web`: first search the story (Google and the
   *  other searches), read the pages that tell the same story and add them to the sources. */
  regenerate: (id: number, opts: { tone: string; note?: string; min_words?: number | null; max_words?: number | null; use_web?: boolean }) =>
    request<ArticleDetail>(`/api/articles/${id}/regenerate`, { method: 'POST', body: json(opts) }),
  headlineIdeas: (id: number) => request<{ options: HeadlineIdea[] }>(`/api/articles/${id}/headlines`, { method: 'POST' }),
  polish: (id: number, action: PolishAction, body_md?: string) =>
    request<{ body_md: string; summary_of_changes: string | null }>(`/api/articles/${id}/polish`, {
      method: 'POST',
      body: json({ action, body_md: body_md ?? null }),
    }),
  searchImages: (id: number, query: string) =>
    request<ArticleDetail>(`/api/articles/${id}/images/search`, { method: 'POST', body: json({ query }) }),
  /** Put exact words (and the photo's credit) on one of the draft's pictures. Instant, no AI. */
  addImageText: (id: number, source_url: string, text: string, position: 'top' | 'bottom', show_credit: boolean) =>
    request<ArticleDetail>(`/api/articles/${id}/images/text`, { method: 'POST', body: json({ source_url, text, position, show_credit }) }),
  /** `image_text`: words to letter onto the picture; leave out for no text. */
  remakeImage: (id: number, source_url: string, instruction: string, image_text?: string) =>
    request<ArticleDetail>(`/api/articles/${id}/images/remake`, { method: 'POST', body: json({ source_url, instruction, image_text }) }),
  /** `design`: a border, frame or layout for the picture (an AI_DESIGNS id); leave out for a plain one. */
  /** check: Claude looks at the new picture and redraws it once when something is wrong (when Claude is set up). */
  generateImage: (id: number, description: string, image_text?: string, design?: string, check = true) =>
    request<ArticleDetail>(`/api/articles/${id}/images/generate`, { method: 'POST', body: json({ description, image_text, design, check }) }),
  /** Claude searches the web for the story; its notes join the draft's sources (paid, about $0.25-0.50 with Opus). */
  claudeResearch: (id: number) => request<ArticleDetail>(`/api/articles/${id}/claude/research`, { method: 'POST' }),
  /** Claude reads the story's photos and flyers; their text joins the sources, and each gets alt text. */
  claudeReadPictures: (id: number) => request<ArticleDetail>(`/api/articles/${id}/claude/read-pictures`, { method: 'POST' }),
  /** Claude writes the description for a new AI picture (nothing is made yet). */
  claudePicturePrompt: (id: number) => request<PicturePrompt>(`/api/articles/${id}/claude/picture-prompt`, { method: 'POST' }),
  /** One of the draft's own pictures (or its organization's logo), for the news card studio to draw. */
  cardPhoto: (id: number, url: string) => request<Blob>(`/api/articles/${id}/images/photo${qs({ url })}`),
  /** Use a card made in the news card studio (uploaded first with uploadImage). */
  useDesignedCard: (id: number, upload_id: string, template: string, photo_url?: string) =>
    request<ArticleDetail>(`/api/articles/${id}/images/design`, { method: 'POST', body: json({ upload_id, template, photo_url: photo_url || null }) }),
  /** select false: only added to the article's pictures (to place inside the story), not made the main one. */
  useUploadedImage: (id: number, upload_id: string, credit?: string, select = true) =>
    request<ArticleDetail>(`/api/articles/${id}/images/upload`, { method: 'POST', body: json({ upload_id, credit: credit || null, select }) }),

  desk: (day?: string, stream: NewsStream = 'p24') => request<DeskDay>(`/api/desk${qs({ day, stream })}`),
  updateDeskItem: (id: number, body: { section?: DeskSection; action?: 'dismiss' | 'restore' }) =>
    request<DeskItem>(`/api/desk/items/${id}`, { method: 'PATCH', body: json(body) }),
  writeDeskItem: (id: number) => request<DraftJob>(`/api/desk/items/${id}/write`, { method: 'POST' }),
  p24Categories: () => request<{ categories: P24Category[]; origin: 'site' | 'saved' | 'snapshot' }>('/api/desk/categories'),
  /** Read the list again and write drafts for the chosen days (runs in the background). */
  /** org_ids: only these organizations (empty or missing: all of them). */
  deskRefresh: (body: { date_from: string; date_to: string; mode: RefreshMode; stream?: NewsStream; org_ids?: string[]; social?: boolean }) =>
    request<DeskRefresh>('/api/desk/refresh', { method: 'POST', body: json(body) }),
  deskRefreshStatus: (stream: NewsStream = 'p24') => request<DeskRefresh | null>(`/api/desk/refresh${qs({ stream })}`),
  socialPosts: (platforms: SocialPlatform[], date_from?: string, date_to?: string, org_ids?: string[], stream: NewsStream = 'p24') =>
    request<SocialRun>('/api/desk/social', { method: 'POST', body: json({ platforms, date_from, date_to, org_ids, stream }) }),
  socialStatus: (stream: NewsStream = 'p24') => request<SocialStatus>(`/api/desk/social${qs({ stream })}`),
  /** The organizations (Potomac24) or news websites (General News) an editor can choose to read. */
  deskOrgs: (stream: NewsStream = 'p24') => request<{ stream: NewsStream; orgs: NewsOrg[] }>(`/api/desk/orgs${qs({ stream })}`),
  orgDrafts: (stream: NewsStream = 'p24') => request<OrgDrafts>(`/api/desk/orgs/drafts${qs({ stream })}`),
  /** Regional brief: the last one, and the progress of a new one (null: none yet). */
  regionalBrief: () => request<BriefState | null>('/api/general/brief'),
  startRegionalBrief: (body: { date_from: string; date_to: string }) => request<BriefState>('/api/general/brief', { method: 'POST', body: json(body) }),
  regionalBriefDocx: () => request<Blob>('/api/general/brief/docx'),
  apifyTokens: () => request<{ tokens: ApifyToken[]; summary: ApifySummary }>('/api/settings/apify'),
  deskSettings: () => request<DeskSettings>('/api/desk/settings'),
  setDeskSettings: (body: Partial<DeskSettings>) => request<DeskSettings>('/api/desk/settings', { method: 'PUT', body: json(body) }),
  writeStoryUpdate: (clusterId: number) => request<ArticleDetail>(`/api/stories/${clusterId}/update`, { method: 'POST' }),
  deleteArticle: (id: number) => request<void>(`/api/articles/${id}`, { method: 'DELETE' }),
  exportArticle: (id: number, format: 'md' | 'json') => request<string>(`/api/articles/${id}/export?format=${format}`),
  /** Save an approved story as a draft on potomac24.com. created: false = it was already there, nothing changed. */
  sendToWordPress: (id: number, override = false) =>
    request<{ article: ArticleDetail; created: boolean; warnings: string[] }>(`/api/articles/${id}/wordpress`, { method: 'POST', body: JSON.stringify({ override }) }),
  exportArticlePdf: (id: number) => request<Blob>(`/api/articles/${id}/export?format=pdf`),

  stories: (params: { hours?: number; status?: string; min_outlets?: number }) =>
    request<Cluster[]>(`/api/stories${qs(params)}`),
  generateStory: (id: number) => request<ArticleDetail>(`/api/stories/${id}/generate`, { method: 'POST' }),
  composeStory: (body: { raw_article_ids: number[]; tone: Tone; note?: string }) =>
    request<ArticleDetail>('/api/stories/compose', { method: 'POST', body: json(body) }),
  composePicked: (body: ComposePickedInput) =>
    request<DraftJob>('/api/stories/compose-picked', { method: 'POST', body: json(body) }),
  draftJobs: () => request<DraftJob[]>('/api/draft-jobs'),
  retryDraftJob: (id: number) => request<DraftJob>(`/api/draft-jobs/${id}/retry`, { method: 'POST' }),
  dismissDraftJob: (id: number) => request<void>(`/api/draft-jobs/${id}/dismiss`, { method: 'POST' }),
  clearFinishedDraftJobs: (stream: NewsStream) => request<void>(`/api/draft-jobs/clear-finished?stream=${stream}`, { method: 'POST' }),
  ignoreStory: (id: number) => request<Cluster>(`/api/stories/${id}/ignore`, { method: 'POST' }),
  raw: (id: number) => request<RawArticleDetail>(`/api/raw/${id}`),

  runNow: () => request<{ mode: string; run_id?: number; message: string }>('/api/pipeline/run', { method: 'POST' }),
  runs: (limit = 30) => request<Run[]>(`/api/pipeline/runs?limit=${limit}`),

  prompts: () => request<Prompt[]>('/api/settings/prompts'),
  promptHistory: (key: string) => request<Prompt[]>(`/api/settings/prompts/${key}/history`),
  savePrompt: (key: string, system: string) =>
    request<Prompt>(`/api/settings/prompts/${key}`, { method: 'PUT', body: json({ system }) }),
  resetPrompt: (key: string) => request<Prompt>(`/api/settings/prompts/${key}/reset`, { method: 'POST' }),
  config: () => request<AppConfig>('/api/settings/config'),
  claudeStatus: () => request<ClaudeStatus>('/api/settings/claude'),
  saveClaude: (body: {
    monthly_limit?: number
    model?: string
    /** low | medium | high | xhigh | max, or auto (each job's own) */
    effort?: string
    features?: Partial<Record<ClaudeFeature, boolean>> | Record<string, boolean>
    /** A feature's own model / effort; "" = back to the default. */
    feature_prefs?: Record<string, { model?: string; effort?: string }>
  }) =>
    request<ClaudeStatus>('/api/settings/claude', { method: 'PUT', body: json(body) }),
  claudeTest: () => request<{ answer: string; cost: number; model: string }>('/api/settings/claude/test', { method: 'POST' }),
}
