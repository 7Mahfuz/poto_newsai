import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { ArticleDetail, ClaudeFeature, ClaudeStatus } from './types'

/** Why a Claude feature can't be used now (still loading, not set up, limit used up, switched off in Settings);
 *  null when it can. */
export function claudeReason(status: ClaudeStatus | undefined, feature: ClaudeFeature): string | null {
  if (!status) return 'Checking whether Claude is set up…'
  const f = status.features.find((x) => x.key === feature)
  if (f && !f.on) return `${f.label} with Claude is switched off in Settings > Claude.`
  return status.blocked
}

/** Dollars: cents for amounts of a cent or more, "<$0.01" below that. */
export function money(n: number): string {
  if (n <= 0) return '$0.00'
  if (n < 0.01) return '<$0.01'
  return `$${n.toFixed(2)}`
}

/** Claude's status, shared by Settings and the Review page (one request, refreshed after each paid call). */
export function useClaudeStatus() {
  return useQuery({ queryKey: ['claude'], queryFn: api.claudeStatus, staleTime: 30_000 })
}

// Pictures Claude can read: real photos, flyers and the editors' uploads (as the server's claude.story_pictures).
const NOT_STORY_PICTURES = new Set(['card', 'design', 'ai_generated', 'ai_edit', 'text', 'company', 'congress'])

export function storyPictures(article: ArticleDetail, limit = 4): string[] {
  const urls = (article.image_candidates ?? [])
    .filter((c) => !c.stock && !c.ai_generated && !c.person && !c.text_added && !NOT_STORY_PICTURES.has(c.provider))
    .map((c) => c.url)
  for (const s of article.sources) if (s.image_url) urls.push(s.image_url)
  return [...new Set(urls)].slice(0, limit)
}
