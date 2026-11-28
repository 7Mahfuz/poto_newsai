import { NewsScan } from '../components/NewsScan'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import type { SourceList } from '../lib/types'

export function LatestNewsScan({ list }: { list: SourceList }) {
  const orgs = list.organizations.filter((o) => o.feeds.length).length
  const feedCount = list.organizations.reduce((n, o) => n + o.feeds.length, 0)
  return (
    <NewsScan
      title="Latest news"
      autoScan
      modes={[
        {
          key: 'potomac24',
          label: 'Potomac24 list',
          run: () => api.scanPotomac24(),
          feedCount,
          intro: (
            <>
              Fetched fresh from {plural(orgs, 'organization')}: their own websites and news feeds, plus articles other outlets wrote
              about them. Nothing is saved until you ask for a story.
            </>
          ),
        },
      ]}
    />
  )
}
