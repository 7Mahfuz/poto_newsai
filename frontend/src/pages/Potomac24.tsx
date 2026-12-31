import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ChevronDown, CircleCheck, Clock, ExternalLink, FileText, FlaskConical, ListChecks, MapPin, Plus, Settings2, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { RunButton } from '../components/RunButton'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, PageHeader, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { host, plural } from '../lib/format'
import type { CapabilityLevel, Channel, OrgFeed, OrgGroup, OrgStatus, SourceList, SourceListOrg, SourceTest } from '../lib/types'
import { sourceBody } from '../lib/sources'
import { LatestNewsScan } from './Potomac24Scan'
import { LevelIcon, SourceListDialog, StatusBadge } from './Potomac24SourceList'
import { CHANNELS, LEVEL, LINK_LABEL, LINK_ORDER, STATUS, STATUS_ORDER } from '../lib/potomac24'
import { TestPreview } from './Sources'

/** Word report on the gaps: what each needs (API, paid service, permission) and the cost.
 *  Rebuilt from the source list by docs/potomac24/build_source_gaps_doc.js. */
const GAPS_REPORT = '/docs/Potomac24-Source-Gaps.docx'

function GapsReportLink({ compact }: { compact?: boolean }) {
  return (
    <Tip tip={{ title: 'Download gaps & costs report', description: 'Word document detailing what each missing channel needs (API key, paid service, or permission) and estimated costs.' }}>
      <a
        href={GAPS_REPORT}
        download
        className={clsx(
          'inline-flex items-center gap-2 rounded-lg font-medium whitespace-nowrap transition-colors',
          compact
            ? 'text-xs font-medium text-accent hover:underline'
            : 'h-10 border border-line bg-panel px-4 text-sm text-ink hover:border-faint hover:bg-panel-2',
        )}
      >
        <FileText className={compact ? 'size-3.5' : 'size-4'} />
        {compact ? "What it takes to fill the gaps (Word)" : "Gaps & costs report (.docx)"}
      </a>
    </Tip>
  )
}

export function Potomac24() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const list = useQuery({ queryKey: ['potomac24-sources'], queryFn: api.potomac24Sources })
  const [filter, setFilter] = useState<OrgStatus | 'all'>('all')
  const [setupOpen, setSetupOpen] = useState(false)
  const [listOpen, setListOpen] = useState(false)
  const [group, setGroup] = useState<OrgGroup>('core')

  /** From the source list dialog: open the setup section and scroll to that organization's feeds. */
  function showFeeds(orgId: string) {
    setListOpen(false)
    setFilter('all')
    setGroup(allOrgs.find((o) => o.id === orgId)?.group ?? 'core')
    setSetupOpen(true)
    requestAnimationFrame(() => document.getElementById(`org-${orgId}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['potomac24-sources'] })
    qc.invalidateQueries({ queryKey: ['sources'] })
  }

  const allOrgs = list.data?.organizations ?? []
  const coreCount = allOrgs.filter((o) => o.group === 'core').length
  const companyCount = allOrgs.length - coreCount
  const orgs = allOrgs.filter((o) => o.group === group)
  // "Test or follow" in the source list popup of another page lands here with ?feeds=<organization>.
  const [params, setParams] = useSearchParams()
  const wanted = params.get('feeds')
  useEffect(() => {
    if (!wanted || !list.data) return
    showFeeds(wanted)
    setParams({}, { replace: true })
  })

  const pendingReady = orgs.flatMap((o) => o.feeds.filter((f) => f.quality === 'ready' && !f.added).map((f) => ({ o, f })))
  const addedCount = orgs.reduce((n, o) => n + o.feeds.filter((f) => f.added).length, 0)

  const addAll = useMutation({
    mutationFn: async (items: typeof pendingReady) => {
      const failed: string[] = []
      for (const { o, f } of items) {
        try {
          await api.createSource(sourceBody(o, f))
        } catch (e) {
          failed.push(`${o.name} (${f.label}): ${(e as Error).message}`)
        }
      }
      return { added: items.length - failed.length, failed }
    },
    onSuccess: ({ added, failed }) => {
      if (added) toast.success(`Added ${added} source${added === 1 ? '' : 's'}`, { description: 'NewsAI will now check them every hour by itself.' })
      if (failed.length) toast.error(`${failed.length} source${failed.length === 1 ? '' : 's'} not added`, { description: failed.join('\n') })
    },
    onSettled: refresh,
  })

  async function askAddAll() {
    const ok = await confirm({
      title: `Follow ${plural(pendingReady.length, 'feed')} automatically?`,
      body: (
        <div className="space-y-2">
          <p>NewsAI will check these every hour, save new articles, and draft a story by itself when several outlets report the same news:</p>
          <ul className="max-h-60 list-disc overflow-y-auto pl-5">
            {pendingReady.map(({ o, f }) => <li key={f.id}>{o.name} <span className="text-faint">· {f.label}</span></li>)}
          </ul>
          <p>Partly working feeds are left out; follow those one by one below. You can pause or remove any of them on the Sources page.</p>
        </div>
      ),
      confirmLabel: 'Follow feeds',
    })
    if (ok) addAll.mutate(pendingReady)
  }

  const counts = Object.fromEntries(STATUS_ORDER.map((s) => [s, orgs.filter((o) => o.status === s).length])) as Record<OrgStatus, number>
  const shown = orgs
    .filter((o) => filter === 'all' || o.status === filter)
    .sort((a, b) => STATUS_ORDER.indexOf(a.status) - STATUS_ORDER.indexOf(b.status))

  const orgsWithNews = orgs.filter((o) => o.feeds.length).length

  return (
    <div>
      <PageHeader
        eyebrow="Potomac24"
        title="Potomac24 news"
        actions={
          <>
            <GapsReportLink />
            <Button
              icon={<ListChecks className="size-4" />}
              onClick={() => setListOpen(true)}
              disabled={!list.data}
              tip={{ title: 'Potomac24 source list', description: 'See every organization on the Potomac24 list, with links, status, and edit/import tools.' }}
              disabledReason={!list.data ? 'The list is still loading.' : undefined}
            >
              Source list{list.data ? ` (${allOrgs.length})` : ''}
            </Button>
          </>
        }
      >
        What the {coreCount || 16} organizations on the Potomac24 list are posting, plus what other outlets write about them.
        Find something worth covering and the AI writes a story for you to review.
      </PageHeader>

      {list.isLoading ? (
        <div className="space-y-2">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>
      ) : list.isError ? (
        <Empty
          icon={<X className="size-6" />}
          title="Couldn't load the Potomac24 list"
          action={<Button tip={{ title: 'Retry loading', description: 'Fetch the Potomac24 watchlist from the server again.' }} onClick={() => list.refetch()}>Try again</Button>}
        >
          {(list.error as Error).message}
        </Empty>
      ) : (
        <>
          <LatestNewsScan list={list.data!} />
          <SourceListDialog open={listOpen} onClose={() => setListOpen(false)} data={list.data!} onChanged={refresh} onShowFeeds={showFeeds} />

          <section className="mt-12">
            <Tip
              block
              tip={{
                title: setupOpen ? 'Hide feed details' : 'Show feed coverage & setup',
                description: 'Inspect channel compatibility across organizations or turn on hourly automatic following.',
              }}
            >
              <button
                onClick={() => setSetupOpen((o) => !o)}
                aria-expanded={setupOpen}
                className="flex w-full items-start gap-3 rounded-2xl border border-dashed border-line px-4 py-4 text-left transition-colors hover:border-faint hover:bg-panel/40 sm:px-5"
              >
                <Settings2 className="mt-0.5 size-5 shrink-0 text-faint" />
                <div className="min-w-0 flex-1">
                  <p className="font-medium">Behind the scenes: where this news comes from</p>
                  <p className="mt-0.5 text-sm text-muted">
                    Not needed for writing stories. Open it to see which of each organization's channels we can read
                    ({orgsWithNews} of {orgs.length} have at least one), or to have NewsAI follow them every hour by itself.
                  </p>
                </div>
                <ChevronDown className={clsx('mt-1 size-5 shrink-0 text-faint transition-transform', setupOpen && 'rotate-180')} />
              </button>
            </Tip>

            {setupOpen && (
              <div className="mt-4 space-y-8">
                {companyCount > 0 && (
                  <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Which list">
                    <FilterChip active={group === 'core'} onClick={() => setGroup('core')} label="Potomac24 list" count={coreCount} tip="Organizations Potomac24 monitors directly." />
                    <FilterChip active={group === 'companies'} onClick={() => setGroup('companies')} label="Covered companies" count={companyCount} tip="Additional covered companies imported from the spreadsheet." />
                  </div>
                )}
                <Card className="flex flex-wrap items-center gap-3 p-4 sm:p-5">
                  <Clock className="size-5 shrink-0 text-faint" />
                  <div className="min-w-0 flex-1 basis-64">
                    <p className="font-medium">Follow automatically (optional)</p>
                    <p className="mt-0.5 text-sm text-muted">
                      Instead of picking by hand, NewsAI can check these organizations every hour, save new articles, and draft
                      stories by itself when several outlets report the same news. Those drafts also land in the Potomac24 News Review.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {pendingReady.length ? (
                      <Button
                        icon={<Plus className="size-4" />}
                        loading={addAll.isPending}
                        tip={{ title: 'Follow all working feeds', description: 'Subscribe to every ready feed in this list for hourly automatic checks.' }}
                        onClick={askAddAll}
                      >
                        Follow {plural(pendingReady.length, 'working feed')}
                      </Button>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-sm text-success"><CircleCheck className="size-4" /> Following every working feed</span>
                    )}
                    {addedCount > 0 && <RunButton size="sm" variant="outline" />}
                  </div>
                </Card>

                <div>
                  <h2 className="mb-3 block-heading">What we can read from each organization</h2>
                  <CapabilityMatrix data={list.data!} orgs={orgs} />
                </div>

                <div>
                  <h2 className="block-heading">Each organization's feeds</h2>
                  <p className="mt-1 text-sm text-muted">Test a feed to preview what it returns, or follow it so NewsAI checks it every hour.</p>
                  <div className="mb-5 mt-4 flex flex-wrap items-center gap-2">
                    <FilterChip active={filter === 'all'} onClick={() => setFilter('all')} label="All" count={orgs.length} tip="Show every organization regardless of feed readiness." />
                    {STATUS_ORDER.map((s) => (
                      <FilterChip key={s} active={filter === s} onClick={() => setFilter(s)} label={STATUS[s].label} count={counts[s]} tip={list.data!.status_legend[s]} />
                    ))}
                    <span className="ml-auto flex items-center gap-1.5 font-condensed text-xs text-faint">
                      <MapPin className="size-3.5" /> {list.data!.region} · checked {list.data!.checked_on}
                    </span>
                  </div>
                  {filter !== 'all' && <p className="-mt-2 mb-4 text-sm text-muted">{list.data!.status_legend[filter]}</p>}
                  <div className="space-y-3">
                    {shown.map((o) => <OrgCard key={o.id} org={o} onAdded={refresh} />)}
                  </div>
                </div>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}

function CapabilityMatrix({ data, orgs }: { data: SourceList; orgs: SourceListOrg[] }) {
  const [picked, setPicked] = useState<{ org: SourceListOrg; channel: Channel } | null>(null)
  const works = (c: Channel) => orgs.filter((o) => o.capabilities[c].level === 'yes').length
  const partly = (c: Channel) => orgs.filter((o) => o.capabilities[c].level === 'partial').length
  const pickedCap = picked && picked.org.capabilities[picked.channel]

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line-soft px-4 py-3 sm:px-5">
        <div>
          <h2 className="block-heading">What we can collect</h2>
          <p className="text-xs text-faint">Click any cell to see why.<span className="sm:hidden"> Swipe the table sideways for every channel.</span></p>
          <div className="mt-1"><GapsReportLink compact /></div>
        </div>
        <div className="flex flex-wrap gap-3 text-xs text-muted">
          {(Object.keys(LEVEL) as CapabilityLevel[]).map((l) => (
            <span key={l} className="flex items-center gap-1.5"><LevelIcon level={l} /> {LEVEL[l].label}</span>
          ))}
        </div>
      </div>
      {picked && pickedCap && (
        <div className="flex items-start gap-3 border-b border-line-soft bg-panel-2/40 px-4 py-3 text-sm sm:px-5">
          <LevelIcon level={pickedCap.level} />
          <p className="flex-1">
            <span className="font-medium">{picked.org.name} · {CHANNELS.find((c) => c.key === picked.channel)!.label}:</span>{' '}
            <span className="text-muted">{pickedCap.note}</span>
          </p>
          <Tip tip={{ title: 'Close details', description: 'Hide the selected channel explanation.' }}>
            <button aria-label="Close" onClick={() => setPicked(null)} className="text-faint hover:text-ink"><X className="size-4" /></button>
          </Tip>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-sm">
          <thead>
            <tr className="border-b border-line-soft text-left">
              <th className="sticky left-0 z-10 bg-panel px-4 py-2.5 font-condensed text-[0.6875rem] font-normal uppercase tracking-wide text-faint sm:px-5">Organization</th>
              {CHANNELS.map((c) => (
                <Tip key={c.key} tip={{ title: c.label, description: data.channel_legend[c.key] }}>
                  <th className="px-2 py-2.5 text-center font-condensed text-[0.6875rem] font-normal uppercase tracking-wide text-faint">
                    {c.label}
                  </th>
                </Tip>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line-soft">
            {orgs.map((o) => (
              <tr key={o.id} className="hover:bg-panel-2/40">
                <td className="sticky left-0 z-10 max-w-36 bg-panel px-4 py-2 sm:max-w-none sm:px-5">
                  <Tip tip={{ title: o.name, description: 'Scroll to this organization’s feeds below.' }}>
                    <a href={`#org-${o.id}`} className="flex items-center gap-2 hover:text-accent">
                      <span className={clsx('size-2 shrink-0 rounded-full', o.status === 'ready' ? 'bg-success' : o.status === 'partial' ? 'bg-warning' : o.status === 'manual' ? 'bg-info' : 'bg-danger/70')} />
                      <span className="truncate">{o.name}</span>
                    </a>
                  </Tip>
                </td>
                {CHANNELS.map((c) => {
                  const cap = o.capabilities[c.key]
                  const active = picked?.org.id === o.id && picked.channel === c.key
                  return (
                    <td key={c.key} className="px-2 py-1.5 text-center">
                      <Tip tip={{ title: `${o.name} · ${c.label}: ${LEVEL[cap.level].label}`, description: cap.note }}>
                        <button
                          onClick={() => setPicked(active ? null : { org: o, channel: c.key })}
                          aria-label={`${o.name}, ${c.label}: ${LEVEL[cap.level].label}. ${cap.note}`}
                          aria-pressed={active}
                          className={clsx('rounded-md p-1 transition-shadow', active && 'ring-2 ring-accent')}
                        >
                          <LevelIcon level={cap.level} />
                        </button>
                      </Tip>
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-line text-xs text-muted">
              <td className="sticky left-0 z-10 bg-panel px-4 py-2.5 font-medium sm:px-5">Works / partly</td>
              {CHANNELS.map((c) => (
                <td key={c.key} className="px-2 py-2.5 text-center font-condensed">
                  <span className="text-success">{works(c.key)}</span> / <span className="text-warning">{partly(c.key)}</span>
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </div>
    </Card>
  )
}

function FilterChip({ active, onClick, label, count, tip }: { active: boolean; onClick: () => void; label: string; count: number; tip?: string }) {
  return (
    <Tip tip={tip ? { title: label, description: tip } : { title: label, description: `Show ${count} matching organization${count === 1 ? '' : 's'}.` }}>
      <button
        onClick={onClick}
        aria-pressed={active}
        className={clsx(
          'rounded-lg border px-3 py-1.5 text-sm transition-colors',
          active ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line-soft text-muted hover:border-line hover:text-ink',
        )}
      >
        {label} <span className="ml-1 font-condensed text-xs text-faint">{count}</span>
      </button>
    </Tip>
  )
}

function OrgCard({ org, onAdded }: { org: SourceListOrg; onAdded: () => void }) {
  return (
    <Card className="scroll-mt-20 p-4 sm:p-5">
      <div id={`org-${org.id}`} className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-semibold">{org.name}</h3>
        <StatusBadge status={org.status} />
        <span className="font-condensed text-[0.6875rem] uppercase tracking-wide text-faint">{org.org_type}</span>
      </div>
      <p className="mt-1.5 text-sm text-muted">{org.note}</p>
      <div className="mt-3 flex flex-wrap gap-1.5">
        {LINK_ORDER.filter((k) => org.links[k]).map((k) => (
          <Tip key={k} tip={{ title: `${org.name} · ${LINK_LABEL[k]}`, description: org.links[k] }}>
            <a
              href={org.links[k]}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 rounded-md border border-line-soft px-2 py-1 text-xs text-muted transition-colors hover:border-accent/40 hover:text-accent"
            >
              {LINK_LABEL[k]} <ExternalLink className="size-3" />
            </a>
          </Tip>
        ))}
      </div>

      {org.feeds.length ? (
        <ul className="mt-4 divide-y divide-line-soft rounded-xl border border-line-soft">
          {org.feeds.map((f) => <FeedRow key={f.id} org={org} feed={f} onAdded={onAdded} />)}
        </ul>
      ) : (
        <p className="mt-4 rounded-xl border border-dashed border-line px-4 py-3 text-sm text-faint">
          No feed we can read yet, so there's nothing to follow. The matrix above shows what was tried.
        </p>
      )}
    </Card>
  )
}

function FeedRow({ org, feed, onAdded }: { org: SourceListOrg; feed: OrgFeed; onAdded: () => void }) {
  const confirm = useConfirm()
  const [test, setTest] = useState<SourceTest | null>(null)
  const [showTest, setShowTest] = useState(false)

  const runTest = useMutation({
    mutationFn: () => api.testSource({ type: feed.type, url: feed.url, selectors: feed.selectors ?? null }),
    onMutate: () => setShowTest(true),
    onSuccess: setTest,
    onError: (e: Error) => setTest({ ok: false, method: null, feed_url: null, feed_title: null, items: [], error: e.message }),
  })

  const add = useMutation({
    mutationFn: () => api.createSource(sourceBody(org, feed)),
    onSuccess: () => {
      toast.success(`Following ${org.name} · ${feed.label}`, { description: 'NewsAI will check it every hour by itself.' })
      onAdded()
    },
    onError: (e: Error) => toast.error(`${feed.label} wasn't followed`, { description: e.message }),
  })

  async function askAdd() {
    if (feed.quality !== 'ready') {
      const ok = await confirm({
        title: `Follow "${feed.label}" anyway?`,
        body: <><p>{feed.note ?? 'This feed is only partly useful.'}</p><p className="mt-2">Run Test first to see what it would bring in.</p></>,
        confirmLabel: 'Follow anyway',
      })
      if (!ok) return
    }
    add.mutate()
  }

  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium">{feed.label}</span>
            {feed.quality === 'partial' && (
              <span className="rounded border border-warning/25 bg-warning/10 px-1 font-condensed text-[0.6875rem] uppercase text-warning">partial</span>
            )}
          </div>
          <Tip tip={{ title: `${org.name} · ${feed.label}`, description: feed.url }}>
            <p className="truncate font-condensed text-xs text-faint">
              {feed.type} · {host(feed.url)} · {feed.category}{feed.note ? ` · ${feed.note}` : ''}
            </p>
          </Tip>
        </div>
        <div className="flex gap-2">
          <Button
            size="sm"
            icon={<FlaskConical className="size-4" />}
            loading={runTest.isPending}
            tip={{ title: 'Test feed', description: 'Preview recent articles returned by this feed before following.' }}
            onClick={() => runTest.mutate()}
          >
            Test
          </Button>
          {feed.added ? (
            <Tip tip={{ title: 'Following feed', description: 'Already followed. Click to inspect or pause it on the Sources page.' }}>
              <Link to="/sources" className="inline-flex h-8 items-center gap-1.5 rounded-lg px-3 font-condensed text-sm font-semibold text-success hover:bg-success/10">
                <CircleCheck className="size-4" /> Following
              </Link>
            </Tip>
          ) : (
            <Button
              size="sm"
              variant={feed.quality === 'ready' ? 'primary' : 'outline'}
              icon={<Plus className="size-4" />}
              loading={add.isPending}
              tip={{ title: 'Follow feed', description: 'Subscribe to this feed so NewsAI collects from it every hour.' }}
              onClick={askAdd}
            >
              Follow
            </Button>
          )}
        </div>
      </div>
      {showTest && (
        <div className="mt-3">
          <div className="mb-2 flex justify-end">
            <Tip tip={{ title: 'Hide preview', description: 'Collapse the test preview output.' }}>
              <button onClick={() => setShowTest(false)} className="text-xs text-faint hover:text-ink">Hide preview</button>
            </Tip>
          </div>
          <TestPreview test={test} loading={runTest.isPending} />
        </div>
      )}
    </li>
  )
}
