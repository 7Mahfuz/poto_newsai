import { samePicture, storyPictures } from './bodyImages.ts'
export type SourceType = 'rss' | 'website' | 'sitemap' | 'wordpress' | 'events' | 'youtube' | 'calendar' | 'newsletter'
export type Health = 'ok' | 'warning' | 'error' | 'unknown'
export type ArticleStatus = 'draft' | 'approved' | 'rejected' | 'published'

export interface Source {
  id: number
  name: string
  type: SourceType
  url: string
  feed_url: string | null
  category: string
  active: boolean
  fetch_interval_min: number
  selectors: Record<string, string> | null
  last_fetched_at: string | null
  last_error: string | null
  health: Health
  articles_count: number
  created_at: string
}

export interface SourceInput {
  name: string
  type: SourceType
  url: string
  category: string
  active?: boolean
  fetch_interval_min?: number
  selectors?: Record<string, string> | null
}

export interface PreviewItem {
  url: string
  title: string
  summary: string | null
  published_at: string | null
  image_url: string | null
}

export interface SourceTest {
  ok: boolean
  method: string | null
  feed_url: string | null
  feed_title: string | null
  items: PreviewItem[]
  error: string | null
}

export interface SourceRef {
  id: number
  name: string
  category: string
}

export interface RawArticle {
  id: number
  url: string
  title: string
  author: string | null
  published_at: string | null
  fetched_at: string
  image_url: string | null
  status: string
  source: SourceRef
  /** False until the full text is extracted; such articles can't be used to build a draft yet. */
  has_text: boolean
}

export interface Facts {
  headline_topic?: string
  who?: string[]
  where?: string | null
  when?: string | null
  facts?: string[]
  quotes?: { speaker: string; text: string }[]
  category?: string
  _model?: string
}

export interface RawArticleDetail extends RawArticle {
  text: string | null
  feed_summary: string | null
  facts: Facts | null
  /** Links found in the page (apply / register first); null = the page was read before links were kept. */
  links?: SourceLink[] | null
  /** The other photos in the page or post; null = never read. */
  images?: { url: string; alt: string }[] | null
}

/** What a draft is about: its badge on the Potomac24 News Review, Review page and Potomac24 Daily Desk. */
export type StoryType = 'news' | 'event' | 'funding' | 'pitch'

/** What a reader can do with a link: apply, register, donate, volunteer, or take part (survey, vote, petition). */
export type ActionLinkKind = 'apply' | 'register' | 'donate' | 'volunteer' | 'participate'

/** A link in a source: a way to take part, the program's / event's own page, or a link in the article. */
export interface SourceLink {
  url: string
  text: string
  kind: ActionLinkKind | 'source' | 'link'
  /** "page" when found on the page outside the article text. */
  in?: 'page'
}

/** An application deadline or an event / pitch day, from the cards or the Potomac24 Daily Desk event behind a draft. */
export interface KeyDate {
  label: string
  /** YYYY-MM-DD when date_only, else a full timestamp. */
  at: string
  date_only: boolean
  time?: string | null
  kind: 'deadline' | 'event'
  /** The program or event it belongs to (roundups have several). */
  what: string
}

/** Which review page a draft belongs to. */
export type NewsStream = 'p24' | 'medtech' | 'general'
/** General News states. */
export type Region = 'DC' | 'MD' | 'VA' | 'PA'

/** What a draft still needs before approving. */
export type DraftNeeds = 'ready' | 'photo' | 'text'

export interface ArticleCard {
  id: number
  headline: string
  dek: string | null
  summary: string | null
  category: string
  tags: string[] | null
  image_url: string | null
  status: ArticleStatus
  originality_score: number | null
  fact_verdict: string | null
  needs: DraftNeeds
  source_names: string[]
  source_count: number
  /** The source pages' own headlines, newest first (one per wording): "Original headline" on the card. */
  source_headlines: { source: string; title: string; url: string }[]
  /** Sources that are social media posts (LinkedIn, Facebook, Instagram). */
  social_posts: SocialPostLink[]
  /** A source that is a website page, not a social post: the "Website" badge. */
  website_url: string | null
  /** Newest publish time among the sources, or null when no source gave one. */
  source_published_at: string | null
  story_type: StoryType
  /** p24 = Potomac24 News Review; general = General News Review (regional news websites). */
  stream: NewsStream
  /** General news: the state the outlet covers. */
  region: Region | null
  /** How to apply / register, from the sources. */
  apply_links: SourceLink[]
  /** Source pages plus the links found in them. */
  link_count: number
  key_dates: KeyDate[]
  /** Words in the story's body (not the link box). */
  word_count: number
  /** When we drafted this article. */
  created_at: string
  /** Who opened it, latest first. */
  opened_by: StoryOpener[]
  /** A draft somebody opened: it is on the Checked tab. */
  checked: boolean
}

export interface StoryOpener {
  name: string
  you: boolean
  first_at: string
  last_at: string
  checked: boolean
}

export interface StoryViews {
  opened: StoryOpener[]
  /** Who has not opened it yet; null for people who don't manage users. */
  not_opened: { name: string; you: boolean }[] | null
  checked: boolean
}

export interface SocialPostLink {
  platform: 'linkedin' | 'facebook' | 'instagram'
  url: string
}

export interface ImageCandidate {
  url: string
  thumb?: string
  credit: string
  link?: string
  /** upload | listing | published | source (the story's own photo) | company (the organization's website photo) |
   *  card (the Potomac24 news card) | design (a card made in the news card studio) | pexels | unsplash | openverse | wikimedia | congress (official portrait) |
   *  ai_edit | ai_generated | text (a picture with the editor's text on it) */
  provider: string
  /** Found by keywords in a stock library: shows nothing of the story itself. */
  stock?: boolean
  /** A photo from another outlet's page telling the same story (coverage), and how sure that match is. */
  coverage_verdict?: 'same' | 'maybe' | null
  /** A card made in the news card studio: which template. Its photo, if any, is in based_on. */
  design_template?: string
  /** An AI picture's border, frame or layout (AI_DESIGNS id). */
  design?: string
  /** What the picture shows, in one sentence (Claude read it): its alt text. */
  alt?: string
  /** Claude looked at this new AI picture. ok null: the check couldn't run (error says why). */
  claude_check?: {
    ok: boolean | null
    problems?: string[]
    /** Made again from Claude's corrected description; first_problems are what was wrong with the first try. */
    redrawn?: boolean
    first_problems?: string[]
    first_description?: string
    redraw_error?: string
    error?: string
    cost?: number
  }
  /** The Potomac24 news card: what it was drawn from. */
  card?: { headline: string; label?: string | null; org_name?: string | null; logo_url?: string | null }
  license?: string
  /** Free-licensed or provided to us. False: rights must be confirmed before approving. */
  safe: boolean
  /** Who published the photo (outlet's own photos and remakes of them). */
  outlet?: string
  rights_confirmed?: boolean
  rights_confirmed_by?: string
  /** An AI remake: the photo it was made from, the editor's instruction, and that photo's credit. */
  ai_edited?: boolean
  based_on?: string
  instruction?: string
  /** Words the AI lettered onto the picture (none: a text-free picture). */
  image_text?: string
  original_credit?: string
  /** A new picture the AI made from a description (not based on any photo). */
  ai_generated?: boolean
  /** A public figure's portrait: who it shows, and who they are ("U.S. Senator from MD (Democrat)"). */
  person?: string
  person_about?: string
  /** The editor's exact words drawn on the picture (no AI), and the picture they were drawn on. */
  text_added?: string
  text_base?: string
}

export interface FactCheck {
  verdict: 'pass' | 'warn' | 'fail' | 'unknown'
  unsupported: { claim: string; reason: string }[]
  notes?: string
  /** Claude's web research for this story: its notes (each fact with its page) are one of the draft's sources. */
  claude_research?: ClaudeResearch
  /** Claude read the story's pictures: their text and facts are one of the draft's sources. */
  picture_reading?: PictureReading
  /** General background the AI added to reach the story's length (not from the sources): for the editors to verify. */
  background?: string[]
  model?: string
  /** The text was edited after this check ran. */
  stale?: boolean
  overrides?: { action: string; risks: ReviewRisk[]; by: string; at: string }[]
  /** Potomac24 Daily Desk drafts from social posts: pages (or posts) the same-story double checks kept out of the draft,
   *  and a page found on the web for a post that had no readable link. */
  source_check?: {
    /** own_story: it had been merged into this story; now it's a story of its own on the Potomac24 Daily Desk. */
    left_out: { url: string; title: string; why: string; own_story?: boolean }[]
    /** Same-story sources that arrived after the draft was written (kind: linkedin / facebook / website). */
    added_later?: { url: string; title: string; kind: string }[]
    /** readable false: the site blocks the app, so the draft is the post's brief; the link is for the editor. */
    found_on_web: { url: string; title: string; readable?: boolean } | null
    /** Every page the web search found telling the post's story; readable ones are among the draft's sources. */
    on_web?: { url: string; title: string; readable: boolean }[]
    /** What was searched for the post's story when the draft was written, and what became of each result. */
    search?: PostSearch
    /** What became of each link the post or website article shares (its report, its program page): short is the lnkd.in link it came
     *  from; document: a PDF report; outcome used / background / other_story / unreadable / not_used. */
    post_links?: { url: string; short?: string | null; title: string; document?: boolean; outcome: string; why: string }[]
    /** Linked pages about the organization or program in general: the story uses them for background only. */
    background?: string[]
  }
  /** Find this story on the web (no AI): backend app/services/web_check.py. */
  web_check?: WebCheck
  /** The Review page's Google panel: Google's top results (through Apify) for this story or the editor's words. */
  google?: GoogleSearch
  /** What the last Rewrite with "Read the web first" found: pages added to the sources, and ones it couldn't read. */
  web_rewrite?: WebRewrite
}

export interface WebRewrite {
  searched_at: string
  query: string
  providers: string[]
  errors: Record<string, string>
  added: { url: string; title: string; outlet: string }[]
  not_added: { url: string; title: string | null; why: string }[]
  /** Pages judged the same story, and pages opened. */
  same: number
  opened: number
  /** The editor's earlier Google search was used instead of a new one. */
  google_reused: boolean
}

export interface GoogleSearch {
  query: string
  searched_at: string
  results: { url: string; title: string; snippet: string; outlet: string; published_at: string | null }[]
}

export type WebVerdict = 'same' | 'maybe' | 'different' | 'unreadable'

export interface WebCheckPage {
  url: string
  title: string
  outlet: string
  providers: string[]
  published_at: string | null
  verdict: WebVerdict
  /** For an unreadable page: the guess from the search result's own title and snippet. */
  hint?: WebVerdict
  why: string
  words?: number
  numbers_found?: string[]
  numbers_missing?: string[]
}

export interface WebCheck {
  headline: string
  query: string
  checked_at: string
  providers: string[]
  errors: Record<string, string>
  pages: WebCheckPage[]
  same: number
  own_found?: boolean
  not_opened?: { url: string; title: string; outlet: string; published_at: string | null }[]
  /** The draft's numbers and names: in its own sources, and in how many same-story pages. */
  claims: { kind: 'number' | 'name'; text: string; in_sources: boolean; on_web: number }[]
  summary?: string
  note?: string
  /** Photos from the same-story pages that were added to the picture list. */
  photos_added?: number
  /** A Daily Desk website story: same-story pages from other sites it was written from, when first drafted. */
  added?: { url: string; title: string; outlet: string }[]
}

/** used: combined into the draft · blocked: the site blocks the app · other_story / no_date: read and left out ·
 *  already: one of the draft's sources · skipped: set aside from its search result · not_opened: not read. */
export type SearchOutcome = 'used' | 'blocked' | 'other_story' | 'no_date' | 'already' | 'skipped' | 'not_opened'

export interface PostSearch {
  query: string
  providers: string[]
  errors: Record<string, string>
  searched_at?: string
  note?: string
  results: { url: string; title: string; outlet: string; published_at: string | null; providers: string[]; outcome: SearchOutcome; why: string }[]
}

export interface WebSearchProvider {
  key: string
  name: string
  /** Switched on and usable now. */
  on: boolean
  /** Has what it needs (a key, a server, the Apify token): only then can it be switched on. */
  ready: boolean
  needs: string
  /** Each search uses paid credit. */
  costs_credit: boolean
}

export interface WebSearchList {
  providers: WebSearchProvider[]
  /** An order or switch was saved in Settings (otherwise the .env choices apply). */
  customized: boolean
}

export interface AiProviderChoice {
  key: string
  name: string
  /** Has its key(s) on the server. */
  ready: boolean
  on: boolean
}

/** One kind of AI task with its provider order ("smart": writing & review, "fast": reading articles). */
export interface AiModelChoice {
  id: string
  on: boolean
  /** Typed in on the Settings page (not from .env). */
  added: boolean
}

export interface AiGatewayModels {
  key: string
  name: string
  /** Has its key(s) on the server. */
  ready: boolean
  customized: boolean
  models: AiModelChoice[]
}

export interface AiModelTiers {
  tiers: { key: 'smart' | 'fast'; title: string; providers: AiGatewayModels[] }[]
}

export interface AiModelTest {
  ok: boolean
  model: string
  seconds: number
  answer?: string
  error?: string
}

export interface AiTier {
  key: 'smart' | 'fast'
  title: string
  description: string
  customized: boolean
  providers: AiProviderChoice[]
}

export interface WebSearchTest {
  query: string
  used: string[]
  errors: Record<string, string>
  hits: { url: string; title: string; snippet: string; published_at: string | null; source: string | null; providers: string[] }[]
}

export type ReviewAction = 'approve' | 'reject' | 'publish' | 'reopen'

/** Mirrors backend app/services/editorial.py review_risks(). */
export type ReviewRisk = 'fact_check_failed' | 'fact_check_stale' | 'too_close_to_source' | 'image_rights_unconfirmed'

/** The picker entry of the draft's current image (null for an image that isn't in the list). */
export function chosenImage(a: { image_url?: string | null; image_candidates?: ImageCandidate[] | null }): ImageCandidate | null {
  if (!a.image_url) return null
  return a.image_candidates?.find((c) => c.url === a.image_url) ?? null
}

/** A picture in use (the main one, or one inside the story) is not free-licensed (an outlet's own photo, or an AI
 *  remake of one) and nobody confirmed rights yet. */
export function imageRightsUnconfirmed(a: { image_url?: string | null; image_candidates?: ImageCandidate[] | null; body_md?: string }): boolean {
  const placed = storyPictures(a.body_md)
  return (a.image_candidates ?? []).some(
    (c) => !c.safe && !c.rights_confirmed && (c.url === a.image_url || placed.some((p) => samePicture(p.url, c.url))),
  )
}

export function reviewRisks(a: {
  fact_check: FactCheck | null
  originality_detail: Originality | null
  image_url?: string | null
  image_candidates?: ImageCandidate[] | null
  body_md?: string
}): ReviewRisk[] {
  const risks: ReviewRisk[] = []
  if (a.fact_check?.verdict === 'fail') risks.push('fact_check_failed')
  if (a.fact_check?.stale) risks.push('fact_check_stale')
  if (a.originality_detail?.flagged) risks.push('too_close_to_source')
  if (imageRightsUnconfirmed(a)) risks.push('image_rights_unconfirmed')
  return risks
}

export interface Originality {
  max_overlap: number
  per_source: Record<string, { overlap: number; copied_runs: string[] }>
  rewritten?: boolean
  flagged?: boolean
  /** Max allowed overlap the draft was judged against (ORIGINALITY_MAX_OVERLAP at write time). */
  threshold?: number
  /** Re-scored after an editor changed the text. */
  edited?: boolean
  /** The automatic originality rewrite failed (AI unavailable); the draft kept its first wording. */
  rewrite_failed?: string
}

/** Fallback for drafts written before the threshold was stored on them. */
export const DEFAULT_OVERLAP_THRESHOLD = 0.12

/** What PATCH /api/articles/{id} accepts: article fields, plus confirming rights to the main image (or the one at image_rights_url). */
export type ArticlePatch = Partial<ArticleDetail> & { image_rights_confirmed?: boolean; image_rights_url?: string; image_rights_urls?: string[] }

export interface ArticleDetail {
  id: number
  cluster_id: number | null
  /** Which review page it belongs to. */
  stream: NewsStream
  region: Region | null
  headline: string
  slug: string
  dek: string | null
  body_md: string
  summary: string | null
  key_points: string[] | null
  fact_map: { claim: string; source_ids: number[] }[] | null
  category: string
  tags: string[] | null
  image_url: string | null
  image_credit: string | null
  image_candidates: ImageCandidate[] | null
  /** potomac24.com categories, main one first. */
  p24_categories: string[] | null
  story_type: StoryType
  key_dates: KeyDate[]
  /** Words in the story's body (not the link box). */
  word_count: number
  status: ArticleStatus
  originality_score: number | null
  originality_detail: Originality | null
  fact_check: FactCheck | null
  model_used: string | null
  prompt_version: number | null
  reviewer_notes: string | null
  rating: number | null
  created_at: string
  updated_at: string
  reviewed_at: string | null
  /** Sent to potomac24.com as a draft (Posts > News AI Post). */
  wordpress: { post_id: number; edit_url: string; sent_at: string } | null
  sources: RawArticleDetail[]
}

export interface ArticleList {
  items: ArticleCard[]
  total: number
  page: number
  size: number
  /** By status; `draft` includes the checked ones. */
  counts: Partial<Record<ArticleStatus, number>>
  /** Drafts somebody opened. */
  checked_count: number
  category_counts: Record<string, number>
  type_counts: Partial<Record<StoryType, number>>
  /** General news drafts by state (respects the other filters, not the state filter itself). */
  region_counts: Partial<Record<Region, number>>
  /** Drafts in review by what they still need; empty on the other tabs. */
  needs_counts: Partial<Record<DraftNeeds, number>>
  /** For each hidden outlet word, how many drafts in these days it keeps out of view */
  hidden_counts: Record<string, number>
  /** Outlets (source names) with drafts in these days, before hiding: for the "Hide an outlet" menu */
  source_counts: Record<string, number>
}

export type Tone = 'neutral' | 'explanatory' | 'brief' | 'detailed'

export interface Cluster {
  id: number
  title: string
  status: string
  first_seen: string
  updated_at: string
  article_count: number
  outlets: string[]
  generated_id: number | null
  /** Living stories: the published article and what arrived after it was published. */
  published_id: number | null
  published_at: string | null
  new_since_published: number
  /** An update draft already written for the new articles. */
  update_draft_id: number | null
  /** Automatic draft attempts by the pipeline (it stops after 3). */
  generation_attempts: number
  last_error: string | null
  articles: RawArticle[]
}

export interface Run {
  id: number
  trigger: string
  status: 'running' | 'success' | 'partial' | 'failed'
  current_step: string | null
  started_at: string
  finished_at: string | null
  stats: Record<string, Record<string, number | string>> | null
  errors: { step?: string; error: string; source?: string; url?: string; cluster?: number }[] | null
}

/** One news list on the dashboard. today: written in the last 24 hours. */
export interface DashboardNews {
  draft: number
  approved: number
  published: number
  today: number
  /** Drafts in review by what they still need. */
  needs: Record<DraftNeeds, number>
  latest: { id: number; headline: string; created_at: string; image_url: string | null; org_name: string | null }[]
}

/** A section of the Maryland MedTech list. draft_org_ids: the people and organizations its drafts come from. */
export interface MedtechSection {
  key: string
  title: string
  note: string | null
  people: number
  orgs: number
  drafts: number
  draft_org_ids: string[]
}

export interface Dashboard {
  /** false: nothing is read or written by itself (Settings > Automatic news). */
  auto_news: boolean
  ai_ready: boolean
  checking: boolean
  last_check_at: string | null
  next_run_at: string
  p24: DashboardNews
  medtech: DashboardNews & { people: number; orgs: number; links: number; to_check: number; sections: MedtechSection[] }
}

export interface Prompt {
  key: string
  version: number
  system: string
  created_at: string
}

export interface KeyUsage {
  key: string
  calls: number
  rate_limited: number
  cooling_down_s: number
}

export interface AppConfig {
  models: Record<string, string>
  keys: Record<string, boolean>
  key_counts: { gemini_web?: number; gemini: number; groq: number; freemodel?: number; bynara?: number; tokenharbor?: number; openrouter?: number; cloudflare?: number; apify?: number }
  key_usage: Record<string, KeyUsage[]>
  pipeline: Record<string, number>
}

/** Potomac24 organization list (backend/app/data/potomac24_sources.json). */
export type OrgStatus = 'ready' | 'partial' | 'unusable' | 'blocked' | 'manual'
export type OrgLinkKind = 'website' | 'linkedin' | 'facebook' | 'youtube' | 'events'
export type Channel = 'website' | 'news' | 'events' | 'mentions' | 'linkedin' | 'facebook' | 'youtube'
/** yes = works, partial = works with caveats, no = tried and not possible, none = nothing to try */
export type CapabilityLevel = 'yes' | 'partial' | 'no' | 'none'

export interface OrgFeed {
  id: string
  channel: Channel
  label: string
  type: SourceType
  url: string
  category: string
  selectors?: Record<string, string>
  quality: 'ready' | 'partial'
  note?: string
  /** True when this feed is already a source. */
  added: boolean
  /** What the feed returned the last time it was scanned or re-checked (null: never scanned). */
  health: FeedHealth | null
}

export interface FeedHealth {
  ok: boolean
  count: number
  error: string | null
  method: string | null
  checked_at: string
  /** Failed scans in a row. */
  fail_streak: number
  last_ok_at: string | null
}

export type OrgGroup = 'core' | 'companies'

export interface SourceListOrg {
  id: string
  name: string
  org_type: string
  /** core: the Potomac24 organization list; companies: companies Potomac24 has covered (second sheet). */
  group: OrgGroup
  /** A Potomac24 story about this company (covered-companies sheet). */
  coverage_url?: string
  /** Sender addresses or domains of its newsletters in the newsletter inbox. */
  newsletter_from?: string | null
  links: Partial<Record<OrgLinkKind, string>>
  status: OrgStatus
  note: string
  capabilities: Record<Channel, { level: CapabilityLevel; note: string }>
  feeds: OrgFeed[]
}

export interface SourceList {
  title: string
  origin: string
  checked_on: string
  region: string
  status_legend: Record<OrgStatus, string>
  channel_legend: Record<Channel, string>
  organizations: SourceListOrg[]
  /** True once the list was edited or imported in the app (it then lives in the database). */
  edited: boolean
  youtube_enabled: boolean
  /** The newsletter mailbox (NEWSLETTER_IMAP_*) is configured on the server. */
  newsletter_enabled: boolean
}

export interface OrgInput {
  name: string
  org_type: string
  links: Partial<Record<OrgLinkKind, string>>
  note?: string | null
  status?: OrgStatus
  group?: OrgGroup
  newsletter_from?: string | null
}

export interface RecheckResult {
  checked_on: string
  feeds_ok: number
  feeds_failed: number
  changes: { org_id: string; name: string; from: OrgStatus; to: OrgStatus }[]
}

export interface SheetImportResult {
  group: OrgGroup
  rows: number
  added: string[]
  updated: string[]
  unchanged: number
}

/** One item found by a Potomac24 scan (nothing is saved). */
export interface ScanItem {
  url: string
  title: string
  summary: string | null
  published_at: string | null
  /** Set for event listings: when the event starts. */
  event_start: string | null
  image_url: string | null
  org_id: string
  org_name: string
  feed_id: string
  feed_label: string
  /** The feed it came from (links a pick to a saved source). */
  feed_url: string
  category: string
  channel: Channel | null
  /** A draft already written from this headline (open it instead of paying the AI to write it again). */
  article_id?: number | null
  article_status?: ArticleStatus | null
}

export interface ScanFeed {
  feed_id: string
  org_id: string
  org_name: string
  label: string
  channel: Channel | null
  type: SourceInput['type']
  url: string
  added: boolean
  ok: boolean
  count: number
  method: string | null
  error: string | null
}

export interface ScanResult {
  scanned_at: string
  /** News and past events, newest first; undated last. */
  items: ScanItem[]
  /** Upcoming events, soonest first. */
  events: ScanItem[]
  feeds: ScanFeed[]
}

/** Write one draft from scan items the editor ticked. */
export interface ComposePickedInput {
  items: {
    url: string
    title: string
    outlet: string
    feed_url: string | null
    category: string
    summary: string | null
    published_at: string | null
    image_url: string | null
  }[]
  tone: Tone
  note?: string
  /** Write it even though a draft from the same articles exists. */
  force?: boolean
}

/** A story being written in the background from picked articles. */
export interface DraftJob {
  id: number
  /** The first picked headline. */
  title: string
  /** waiting = the AI was rate-limited; it starts again by itself once the other stories are done. */
  status: 'queued' | 'running' | 'waiting' | 'done' | 'failed'
  step: 'reading' | 'writing' | null
  /** While waiting: it starts again after this (and once no other story is being written). */
  retry_at: string | null
  /** How many times it has had to wait for the AI. */
  ai_waits: number
  article_id: number | null
  headline: string | null
  /** Articles read in full and used. */
  used: number
  /** Articles (or Funding / Pitch competition cards) picked. */
  picked: number
  /** picks = articles from a scan · cards = Funding / Pitch competition cards · signals = Scoop Radar records */
  origin: 'picks' | 'cards' | 'workspace' | 'signals' | 'desk'
  /** Whose review page lists it (missing from an older server: Potomac24). */
  stream?: NewsStream
  skipped: { url: string; title: string; reason: string }[] | null
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

/** Full text of one article page, pulled on demand. */
export interface ReadArticle {
  ok: boolean
  url: string
  title: string | null
  author: string | null
  published_at: string | null
  image_url: string | null
  text: string | null
  error: string | null
}

/** A photo attached on the "From transcript" page (stored by the API, public URL). */
// ---- Funding, pitch competitions & events ----

export type OpportunityKind = 'funding' | 'pitch' | 'event'
/** review = waiting for an editor · approved = live · hidden = not shown */
export type OpportunityStatus = 'review' | 'approved' | 'hidden'

export interface OpportunityFields {
  title: string
  organizer: string | null
  summary: string | null
  details: string | null
  eligibility: string | null
  amount: string | null
  /** YYYY-MM-DD */
  deadline: string | null
  /** YYYY-MM-DD: pitch day, demo day, info session, or the day of an event */
  event_date: string | null
  /** Start time as written, e.g. "6:00 PM" (events) */
  event_time?: string | null
  location: string | null
  /** "MD, DC" or "National" */
  region: string | null
  apply_url: string | null
  source_url: string | null
  image_url: string | null
  image_credit: string | null
}

export interface Opportunity extends OpportunityFields {
  id: number
  kind: OpportunityKind
  status: OpportunityStatus
  found_via: 'link' | 'search' | 'manual'
  /** The deadline, or for a competition without one, its event day. For an event: its day. */
  closes_on: string | null
  is_closed: boolean
  /** News drafts already written from this card, newest first. */
  stories: { id: number; headline: string; status: ArticleStatus }[]
  created_at: string
  updated_at: string
}

/** Write a news draft from Live cards: one card makes a story, several make a roundup. */
export interface WriteStoryInput {
  ids: number[]
  tone: Tone
  note?: string
}

export interface OpportunityList {
  items: Opportunity[]
  counts: Record<OpportunityStatus, number>
}

export interface OpportunityInput extends OpportunityFields {
  kind: OpportunityKind
  status: OpportunityStatus
  found_via: 'link' | 'manual'
  ai_model?: string | null
}

export interface OpportunityPreview extends OpportunityFields {
  kind: OpportunityKind
  source_url: string
  is_opportunity: boolean
  reason: string | null
  ai_model: string | null
  apply_links: { text: string; url: string }[]
  already_saved_id: number | null
}

export interface DiscoverResult {
  kind: OpportunityKind
  checked: number
  added: Opportunity[]
  /** Events found on event listings (Meetup, Eventbrite, organizations' calendars) */
  from_listings?: number
  not_opportunities: number
  closed: number
  already_known: number
  waiting: number
  errors: string[]
}

export interface UploadedImage {
  id: string
  url: string
  content_type: string
  size: number
}

export interface TranscriptDraftInput {
  transcript: string
  title?: string | null
  organization?: string | null
  event_date?: string | null
  location?: string | null
  instructions?: string | null
  tone: Tone
  photos: { upload_id: string; caption?: string | null; credit?: string | null }[]
}

export type PolishAction = 'shorter' | 'longer' | 'simpler' | 'formal' | 'tighten'

export interface HeadlineIdea {
  headline: string
  dek: string | null
  angle: string | null
}

// ---- Record & transcribe ---------------------------------------------------------------------------------
export type Correction = { wrong: string; right: string }
export type AppliedCorrection = Correction & { count: number }
export type RecordingOrigin = 'recording' | 'upload' | 'typed'

export interface RecordingSummary {
  id: number
  title: string
  origin: RecordingOrigin
  duration_seconds: number | null
  words: number
  preview: string
  created_at: string
  updated_at: string
}

export interface Recording extends RecordingSummary {
  body: string
}

export interface TranscriptEdit {
  text: string
  summary_of_changes: string
  model?: string | null
  corrections: AppliedCorrection[]
}

// --- Magazine setup -------------------------------------------------------------------------------------------

export interface MagazineCategory {
  id: number
  name: string
  parent: number
  count: number
  /** Editor's picks: a filter, never an article's section. */
  special: boolean
}

export interface MagazineTag {
  id: number
  name: string
  count: number
}

export interface MagazineTaxonomy {
  categories: MagazineCategory[]
  tags: MagazineTag[]
}

export interface MagazinePost {
  id: number
  title: string
  excerpt: string
  date: string | null
  link: string
  image: string | null
  categories: number[]
  tags: number[]
  section: string
  editors_pick: boolean
}

export interface MagazinePostPage {
  items: MagazinePost[]
  total: number | null
  total_pages: number
  page: number
}

export type MagazineLayout = 'single' | 'columns'

export interface MagazineOptions {
  post_ids: number[]
  title: string
  subtitle: string
  issue_date: string | null
  intro: string
  layout: MagazineLayout
  group_by_section: boolean
  full_text: boolean
  cover_post_id: number | null
  /** A built-in design, the editor's own HTML template, or an uploaded image as the whole cover. */
  cover_style: CoverStyle
  /** Small label on the cover ("Special edition"); empty shows the month. */
  cover_kicker: string
  /** Accent colour (#rrggbb), or null for the design's own. */
  cover_color: string | null
  /** Show up to four lead headlines on the cover. */
  cover_lines: boolean
  /** The custom cover template (HTML with {{placeholders}}), used when cover_style is "custom". */
  cover_html: string
  /** An uploaded image: the whole cover (cover_style "upload") or the cover photo of the design. */
  cover_upload_id: string | null
  /** "page": the upload is the whole cover; "photo": it replaces the photo in the chosen design. */
  cover_upload_role: 'page' | 'photo'
  /** A QR code on every story page that opens the story on potomac24.com. */
  qr_code: boolean
  qr_position: QrPosition
  /** Colours of the inside pages (the cover keeps its own design), typeface and text size. */
  design_theme: MagazineTheme
  font_family: MagazineFont
  text_size: MagazineTextSize
}

export type MagazineTheme = 'classic' | 'leaf'
export type MagazineFont = 'georgia' | 'times' | 'arial' | 'verdana'
export type MagazineTextSize = 'small' | 'medium' | 'large'

/** The QR code is set into the story's text on the right: at the start of the text or beside its last paragraph. */
export type QrPosition = 'top-right' | 'bottom-right'

export type CoverDesignId = 'classic' | 'bold' | 'minimal' | 'mosaic' | 'split'
export type CoverStyle = CoverDesignId | 'custom' | 'upload'

export interface CoverDesign {
  id: CoverDesignId
  name: string
  description: string
  /** The cover filled with this issue, as a page of its own. */
  html: string
  /** The design's HTML template, to copy and edit. */
  source: string
}

export interface CoverGallery {
  designs: CoverDesign[]
  custom: string | null
  upload: string | null
  placeholders: Record<string, string>
}

export interface CoverAIResult {
  html: string
  summary: string
  fields: { title?: string; subtitle?: string; kicker?: string; color?: string }
  model: string
}

// ---- Potomac24 Daily Desk ------------------------------------------------------------------------------------------------

export type DeskSection = 'news' | 'events' | 'funding'
/** queued (written next run) · writing · drafted · older (not written automatically) · skipped · failed · dismissed · duplicate */
export type DeskStatus = 'queued' | 'writing' | 'drafted' | 'older' | 'skipped' | 'failed' | 'dismissed' | 'duplicate'

export interface DeskArticle {
  id: number
  headline: string
  dek: string | null
  status: ArticleStatus
  image_url: string | null
  image_credit: string | null
  p24_categories: string[]
  has_source_image: boolean
  has_ai_image: boolean
  created_at: string
}

export interface DeskItem {
  id: number
  url: string
  title: string
  summary: string | null
  org_name: string
  channel: string | null
  section: DeskSection
  stream: NewsStream
  /** General news: the state the outlet covers. */
  region: Region | null
  /** The badge: the draft's type once written, else the section's. */
  story_type: StoryType
  status: DeskStatus
  error: string | null
  attempts: number
  image_url: string | null
  published_at: string | null
  event_start: string | null
  found_at: string
  article: DeskArticle | null
  /** The LinkedIn/Facebook posts behind this item (its own, and posts merged into it). */
  social_posts: SocialPostLink[]
  /** The website page behind this story, or null when it's known only from social media: the "Website" badge. */
  website_url: string | null
}

/** "new": only news without a draft; "full": also rewrite the days' drafts still in review. */
export type RefreshMode = 'new' | 'full'

/** Potomac24 News Review "Refresh news" for chosen days. */
export interface DeskRefresh {
  status: 'running' | 'done' | 'failed'
  step: 'scan' | 'social' | 'check' | 'write' | null
  mode: RefreshMode
  date_from: string
  date_to: string
  started_at: string
  finished_at: string | null
  error: string | null
  /** Only these organizations were read (null or missing: all of them). */
  org_ids?: string[] | null
  org_names?: string[]
  stats: {
    orgs?: number
    found?: number
    new?: number
    in_days?: number
    removed?: number
    kept?: number
    writing?: number
    left?: number
    feed_errors?: number
    /** Full refresh: news items (website news and social posts) deleted before reading again */
    cleared?: number
    /** Full refresh: first day whose LinkedIn/Facebook posts were deleted and read again */
    social_from?: string
    /** Full refresh: why the social posts were kept (Apify not set up, already running…) */
    social_kept?: string
    posts?: number
    social_error?: string | null
    /** General News: items outside the client's brief, repeats of another story, and drafts for older important stories */
    off_topic?: number
    repeats?: number
    from_week?: number
  }
}

/** Potomac24 News Review "Get social posts": today's LinkedIn and Facebook posts through Apify. */
export type SocialPlatform = 'linkedin' | 'facebook'

export interface SocialRun {
  status: 'running' | 'done' | 'failed'
  step: 'read' | 'write' | null
  platforms?: SocialPlatform[]
  /** Eastern days read (YYYY-MM-DD); missing on runs from before dates could be chosen (= today) */
  date_from?: string
  date_to?: string
  pages: { linkedin?: number; facebook?: number }
  started_at: string
  finished_at: string | null
  error: string | null
  errors: string[]
  stats: { posts?: number; new?: number; merged?: number; seen?: number; short?: number; writing?: number; left?: number; not_news?: number }
  usage: ApifySummary | null
  /** Only these organizations' pages were read (null or missing: all of them). */
  org_ids?: string[] | null
  org_names?: string[]
}

export interface DeskSettings {
  /** Settings > Automatic news: the hourly check (off: nothing is read or written by itself). */
  auto_news: boolean
  /** The free public sources (Sources page) are read too when a check runs. */
  free_sources: boolean
}

/** An organization (Potomac24 list) or news website (General News) an editor can choose to read. */
export interface NewsOrg {
  id: string
  name: string
  /** General News: DC / MD / VA / PA */
  region: Region | null
  /** General News: news | university | business | government | funding | search; MedTech: org | person */
  kind?: string
  feeds: number
  linkedin: boolean
  facebook: boolean
}

export type BriefStep = 'scan' | 'check' | 'read' | 'write'

/** A story in the Regional brief (sections A-C). */
export interface BriefStory {
  id: number
  headline: string
  url: string
  source: string
  published_at: string
  region: Region | null
  location: string | null
  topic: string
  summary: string | null
  why: string | null
  people: { name: string; role: string }[]
  confirmed: boolean | null
  /** Figures in the AI's text that the source doesn't contain. */
  check: string[]
  /** The page couldn't be read: only the headline and first lines were used. */
  short_source: boolean
  /** Summarized by the AI; false: the summary is the feed's own lines. */
  ai: boolean
  article_id: number | null
}

/** An event, funding program or competition in the Regional brief (sections D and E). */
export interface BriefListing {
  id: number
  kind: OpportunityKind
  title: string
  organizer: string | null
  description: string | null
  eligibility: string | null
  amount: string | null
  date: string | null
  time: string | null
  venue: string | null
  deadline: string | null
  url: string | null
  approved: boolean
}

export interface RegionalBrief {
  date_from: string
  date_to: string
  created_at: string
  sections: {
    top: BriefStory[]
    university: BriefStory[]
    leaders: BriefStory[]
    events: BriefListing[]
    opportunities: BriefListing[]
    leads: { angle: string; why: string | null; interviews: string[]; questions: string[]; stories: number[] }[]
  }
  stats: { found: number; fit: number; in_earlier_briefs: number; more: number; sources: number; unread_sources: number; not_summarized: number }
}

/** The last brief, and the progress of a new one. */
export interface BriefState {
  status: 'running' | 'done' | 'failed'
  step: BriefStep | null
  error: string | null
  started_at: string
  finished_at: string | null
  date_from: string
  date_to: string
  brief: RegionalBrief | null
}

/** The organization cards on the review page: drafts waiting in review, whatever day they were written. */
export interface OrgDrafts {
  stream: NewsStream
  orgs: { id: string; name: string; region: Region | null; logo: string | null; drafts: number; latest_at: string | null }[]
  total: number
  /** Drafts from none of the organizations on the list (recordings, transcripts, funding cards…). */
  other: number
}

/** One token in APIFY_TOKEN, as Apify reports it (the token itself is never sent). */
export interface ApifyToken {
  key: string
  state: 'working' | 'refused' | 'used_up' | 'unreachable'
  username: string | null
  used_usd: number | null
  limit_usd: number | null
  resets_at: string | null
  message: string | null
}

export interface ApifySummary {
  total: number
  working: number
  refused: number
  used_up: number
  unreachable: number
  used_usd: number | null
  limit_usd: number | null
  left_usd: number | null
  resets_at: string | null
}

export interface SocialStatus {
  configured: boolean
  pages: { linkedin: number; facebook: number }
  last: SocialRun | null
}

export interface DeskDay {
  day: string
  today: string
  days: { day: string; total: number; drafted: number }[]
  items: DeskItem[]
  last_run: {
    id: number
    status: string
    current_step: string | null
    started_at: string
    finished_at: string | null
    stats: {
      scan?: Record<string, number>
      write?: Record<string, number>
      cards?: Record<string, number>
      medtech_scan?: Record<string, number>
      medtech_write?: Record<string, number>
      general_scan?: Record<string, number>
      general_write?: Record<string, number | boolean>
    }
  } | null
  stream: NewsStream
  auto: { max_per_run: number; lookback_hours: number; cron_minute: number; ai_images: boolean; orgs: number; enabled: boolean
    /** false: this stream is read and written only when an editor presses Refresh news / Get news. */
    hourly: boolean
    /** Settings > Automatic news (off by default). */
    auto_news: boolean }
  /** General News: the outlets read, by state. Empty for Potomac24. */
  regions: { key: Region; name: string; outlets: string[] }[]
}

export interface P24Category {
  id: number
  name: string
  /** The parent category's name, for sub-categories. */
  parent: string | null
}

/** Claude's web research for a story (Review > Claude). */
export interface ClaudeResearch {
  at: string
  model: string
  notes: string
  pages: { url: string; title: string }[]
  facts: number
  searches: number
  pages_opened: number
  cost: number
  source_id: number
}

/** What Claude read in a story's pictures (Review > Claude). */
export interface PictureReading {
  at: string
  model: string
  pictures: { url: string; text: string; shows: string; facts: string[] }[]
  not_read: { url: string; why: string }[]
  cost: number
  source_id: number | null
}

/** Settings > Claude: set up or not, model, estimated spend and the monthly limit. */
export interface ClaudeStatus {
  configured: boolean
  model: string
  models: { id: string; name: string; note: string; input: number; output: number }[]
  limit: number
  month_spent: number
  today_spent: number
  /** Why Claude can't be used now (not set up, limit used up); null when it can. */
  blocked: string | null
  by_feature: { feature: string; label: string; calls: number; cost: number; searches: number }[]
  recent: { at: string | null; feature: string; label: string; model: string; article_id: number | null; cost: number; tokens_in: number; tokens_out: number; searches: number; ok: boolean; note: string | null }[]
  search_price: number
  /** What Claude may be used for (Settings > Claude switches). */
  /** tools: Claude-only buttons; ai: the free AI's jobs, Claude first when switched on (off to start with). */
  /** model / effort: the feature's own choice; null = the default. */
  features: { key: string; label: string; hint: string; group: 'tools' | 'ai'; on: boolean; model: string | null; effort: string | null }[]
  /** The default effort for every feature without its own; "auto" = each job's built-in effort. */
  effort: string
  efforts: { id: string; name: string; note: string }[]
}

export type Role = 'master' | 'admin' | 'user'
export type Me = { id: number; email: string; name: string; role: Role; built_in: boolean }
export type User = Me & { active: boolean; created_at: string | null; last_login_at: string | null; email_error?: string | null }
export type UserInput = { name: string; email: string; role: Role; password?: string }

export type ClaudeFeature = 'research' | 'read_pictures' | 'picture_prompt' | 'picture_check'

export interface PicturePrompt {
  description: string
  why: string
  cost: number
  photos_seen: number
}
