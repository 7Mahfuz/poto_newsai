import { NewsScan } from '../components/NewsScan'
import type { ScanMode } from '../components/NewsScan'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import type { SourceList } from '../lib/types'

export function LatestNewsScan({ list }: { list: SourceList }) {
  const core = list.organizations.filter((o) => o.group === 'core')
  const companies = list.organizations.filter((o) => o.group === 'companies')
  const feeds = (orgs: typeof core) => orgs.reduce((n, o) => n + o.feeds.length, 0)
  const modes: ScanMode[] = [
    {
      key: 'potomac24',
      label: 'Potomac24 list',
      run: () => api.scanPotomac24(),
      feedCount: feeds(core),
      intro: (
        <>
          Fetched fresh from {plural(core.filter((o) => o.feeds.length).length, 'organization')}: their own websites and news feeds,
          plus articles other outlets wrote about them. Nothing is saved until you ask for a story.
        </>
      ),
    },
  ]
  if (companies.length)
    modes.push({
      key: 'companies',
      label: 'Covered companies',
      run: () => api.scanPotomac24(undefined, 'companies'),
      feedCount: feeds(companies),
      intro: (
        <>
          News from the {plural(companies.length, 'company', 'companies')} Potomac24 has written about before: their own websites plus
          what other outlets say about them. With this many feeds a scan takes a few minutes, so it only runs when you open this tab.
        </>
      ),
    })
  return <NewsScan title="Latest news" autoScan modes={modes} />
}
