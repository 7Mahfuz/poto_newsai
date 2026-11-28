import { useMutation } from '@tanstack/react-query'
import { CircleCheck, Clock, Plus } from 'lucide-react'
import { useMemo } from 'react'
import { toast } from 'sonner'
import { NewsScan } from '../components/NewsScan'
import { RunButton } from '../components/RunButton'
import { Button } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { plural } from '../lib/format'
import { sourceBody } from '../lib/sources'
import type { OrgFeed, ScanFeed, ScanResult, SourceList, SourceListOrg } from '../lib/types'

export function LatestNewsScan({ list, onAdded }: { list: SourceList; onAdded: () => void }) {
  const feedCount = list.organizations.reduce((n, o) => n + o.feeds.length, 0)
  return (
    <NewsScan
      className="mb-10"
      title="Latest news from the list"
      modes={[
        {
          key: 'potomac24',
          label: 'Potomac24 list',
          run: () => api.scanPotomac24(),
          feedCount,
          intro: (
            <>
              Reads all {plural(feedCount, 'feed')} below (RSS where the site has one, otherwise the sitemap or the page itself) and lists
              what they published, newest first. Tick the headlines you want, and the AI writes a story from them.
            </>
          ),
        },
      ]}
      extraSteps={(data) => <AutoCollect data={data} list={list} onAdded={onAdded} />}
    />
  )
}

/** The hands-off alternative: save the feeds and let the hourly run collect and draft by itself. */
function AutoCollect({ data, list, onAdded }: { data: ScanResult; list: SourceList; onAdded: () => void }) {
  const confirm = useConfirm()
  // Read "added" from the source list (refreshed after adding), not from the scan snapshot.
  const index = useMemo(() => {
    const m = new Map<string, { o: SourceListOrg; f: OrgFeed }>()
    for (const o of list.organizations) for (const f of o.feeds) m.set(f.id, { o, f })
    return m
  }, [list])
  const notAdded = data.feeds.filter((f) => f.ok && index.get(f.feed_id) && !index.get(f.feed_id)!.f.added)
  const addedCount = list.organizations.reduce((n, o) => n + o.feeds.filter((f) => f.added).length, 0)

  const add = useMutation({
    mutationFn: async (feeds: ScanFeed[]) => {
      const failed: string[] = []
      for (const sf of feeds) {
        const hit = index.get(sf.feed_id)!
        try {
          await api.createSource(sourceBody(hit.o, hit.f))
        } catch (e) {
          failed.push(`${sf.org_name} (${sf.label}): ${(e as Error).message}`)
        }
      }
      return { added: feeds.length - failed.length, failed }
    },
    onSuccess: ({ added, failed }) => {
      if (added) toast.success(`Added ${plural(added, 'source')}`, { description: 'NewsAI will now check them every hour by itself.' })
      if (failed.length) toast.error(`${plural(failed.length, 'feed')} not added`, { description: failed.join('\n') })
    },
    onSettled: onAdded,
  })

  async function askAdd() {
    const ok = await confirm({
      title: `Follow ${plural(notAdded.length, 'feed')} automatically?`,
      body: (
        <div className="space-y-2">
          <p>NewsAI will check these every hour, save new articles, and draft a story by itself when several outlets cover the same news:</p>
          <ul className="max-h-60 list-disc overflow-y-auto pl-5">
            {notAdded.map((f) => (
              <li key={f.feed_id}>
                {f.org_name} <span className="text-faint">· {f.label} · {f.count} items</span>
                {index.get(f.feed_id)?.f.quality === 'partial' && <span className="text-accent"> · partial: {index.get(f.feed_id)?.f.note ?? 'only partly useful'}</span>}
              </li>
            ))}
          </ul>
          <p>You can pause or remove any of them on the Sources page.</p>
        </div>
      ),
      confirmLabel: 'Follow feeds',
    })
    if (ok) add.mutate(notAdded)
  }

  return (
    <div className="mx-4 mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-dashed border-line px-4 py-3 sm:mx-5">
      <Clock className="size-4 shrink-0 text-faint" />
      <div className="min-w-0 flex-1 basis-64">
        <p className="text-sm font-medium">Prefer it hands-off?</p>
        <p className="text-xs text-muted">
          Follow these feeds and NewsAI checks them every hour, saves new articles, and drafts stories by itself when several outlets
          report the same news. The drafts show up in the Review queue.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {notAdded.length ? (
          <Button size="sm" icon={<Plus className="size-4" />} loading={add.isPending} onClick={askAdd}>
            Follow {plural(notAdded.length, 'feed')}
          </Button>
        ) : (
          <span className="inline-flex items-center gap-1.5 text-xs text-success"><CircleCheck className="size-4" /> Following every feed that answered</span>
        )}
        {addedCount > 0 && <RunButton size="sm" variant="outline" />}
      </div>
    </div>
  )
}
