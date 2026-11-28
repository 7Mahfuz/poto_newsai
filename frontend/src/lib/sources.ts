import { host } from './format'
import type { OrgFeed, ScanItem, SourceListOrg } from './types'

/** The body that turns a Potomac24 list feed into a saved source. */
export const sourceBody = (o: SourceListOrg, f: OrgFeed) => ({
  name: o.feeds.length > 1 ? `${o.name} · ${f.label}` : o.name,
  type: f.type,
  url: f.url,
  category: f.category,
  selectors: f.selectors ?? null,
})

/** Who published a scan item. Mentions feeds (Bing News) link to other outlets, so credit the article's own site. */
export const outletFor = (i: ScanItem) => (i.channel === 'mentions' ? host(i.url) : i.org_name)
