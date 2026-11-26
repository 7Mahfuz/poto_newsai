export type SourceType = 'rss' | 'website' | 'sitemap'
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
}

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
  source_names: string[]
  source_count: number
  created_at: string
}

export interface ImageCandidate {
  url: string
  thumb?: string
  credit: string
  link?: string
  provider: string
  license?: string
  safe: boolean
}

export interface FactCheck {
  verdict: 'pass' | 'warn' | 'fail' | 'unknown'
  unsupported: { claim: string; reason: string }[]
  notes?: string
  model?: string
  /** The text was edited after this check ran. */
  stale?: boolean
  overrides?: { action: string; risks: ReviewRisk[]; by: string; at: string }[]
}

export type ReviewAction = 'approve' | 'reject' | 'publish' | 'reopen'

/** Mirrors backend app/services/editorial.py review_risks(). */
export type ReviewRisk = 'fact_check_failed' | 'fact_check_stale' | 'too_close_to_source'

export function reviewRisks(a: { fact_check: FactCheck | null; originality_detail: Originality | null }): ReviewRisk[] {
  const risks: ReviewRisk[] = []
  if (a.fact_check?.verdict === 'fail') risks.push('fact_check_failed')
  if (a.fact_check?.stale) risks.push('fact_check_stale')
  if (a.originality_detail?.flagged) risks.push('too_close_to_source')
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

export interface ArticleDetail {
  id: number
  cluster_id: number | null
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
  sources: RawArticleDetail[]
}

export interface ArticleList {
  items: ArticleCard[]
  total: number
  page: number
  size: number
  counts: Partial<Record<ArticleStatus, number>>
  category_counts: Record<string, number>
}

export interface Cluster {
  id: number
  title: string
  status: string
  first_seen: string
  updated_at: string
  article_count: number
  outlets: string[]
  generated_id: number | null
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

export interface Dashboard {
  articles: { draft: number; approved: number; published: number; rejected: number; today: number }
  raw_today: number
  sources: { active: number; total: number; health: Partial<Record<Health, number>> }
  stories: { open: number; multi_source_today: number }
  avg_originality: number | null
  series: { at?: string; hour: string; fetched: number; generated: number }[]
  categories: { name: string; count: number }[]
  runs: Run[]
  latest_drafts: { id: number; headline: string; created_at: string; image_url: string | null }[]
  next_run_at: string
  providers: Record<string, boolean>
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
  key_counts: { gemini_web?: number; gemini: number; groq: number }
  key_usage: Record<string, KeyUsage[]>
  pipeline: Record<string, number>
}
