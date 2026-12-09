import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FreeSourcesPaused } from '../components/FreeSources'
import { clsx } from 'clsx'
import { CircleAlert, FlaskConical, Globe, Plus, Rss, Sparkles, Trash2, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useState } from 'react'
import { toast } from 'sonner'
import { NewsScan } from '../components/NewsScan'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, Eyebrow, Field, HealthDot, Input, PageHeader, SafeImg, Select, Skeleton, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { CATEGORY_NAMES } from '../lib/categories'
import { useConfirm } from '../lib/confirm'
import { ago, host } from '../lib/format'
import type { Source, SourceInput, SourceTest, SourceType } from '../lib/types'

const CATEGORIES = CATEGORY_NAMES
const TYPE_LABEL: Record<SourceType, string> = {
  rss: 'RSS / Atom feed',
  website: 'Website (auto-detect)',
  sitemap: 'News sitemap',
  wordpress: 'WordPress (wp-json)',
  events: 'Event listing (schema.org)',
  youtube: 'YouTube channel (needs YOUTUBE_API_KEY)',
  calendar: 'Calendar feed (.ics: Luma, Google Calendar, ?ical=1)',
  newsletter: 'Newsletter emails (needs the newsletter inbox)',
}

export function Sources() {
  const qc = useQueryClient()
  const sources = useQuery({ queryKey: ['sources'], queryFn: api.sources })
  const [editing, setEditing] = useState<Source | 'new' | null>(null)
  const [prefill, setPrefill] = useState<SourceInput | null>(null)
  const suggested = useQuery({ queryKey: ['suggested'], queryFn: api.suggestedSources })
  const activeCount = (sources.data ?? []).filter((x) => x.active).length

  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Partial<SourceInput> }) => api.updateSource(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['sources'] }),
    onError: (e: Error) => toast.error("Source wasn't updated", { description: e.message }),
  })

  return (
    <div>
      <PageHeader
        eyebrow="Sources"
        title="Where the news comes from"
        actions={
          <Button
            variant="primary"
            icon={<Plus className="size-4" />}
            tip={{ title: 'Add source', description: 'Follow a new RSS feed, news website, sitemap, calendar, or newsletter.' }}
            onClick={() => { setPrefill(null); setEditing('new') }}
          >
            Add source
          </Button>
        }
      >
        Scan public news feeds and tick headlines to write a story from them, or follow feeds so NewsAI checks them every hour by itself.
      </PageHeader>

      <FreeSourcesPaused />
      <NewsScan
        className="mb-10"
        title="Find news to write about"
        modes={[
          {
            key: 'suggested',
            label: 'Free public feeds',
            run: () => api.scanSources('suggested'),
            saved: () => api.savedSourceScan('suggested'),
            feedCount: suggested.data?.length ?? 0,
            intro: 'Reads the free US news feeds listed at the bottom of this page (NPR, PBS, NASA, NOAA, government press releases and more). Tick the headlines you want, and the AI writes one story from them.',
          },
          {
            key: 'saved',
            label: 'Your sources',
            run: () => api.scanSources('saved'),
            saved: () => api.savedSourceScan('saved'),
            feedCount: activeCount,
            intro: 'Reads the latest from every source you follow (paused ones are skipped). Tick the headlines you want, and the AI writes one story from them.',
            emptyHint: "You don't follow any active sources yet. Add one below, or scan the free public feeds instead.",
          },
        ]}
      />

      <AnimatePresence>
        {editing && (
          <SourceForm
            key={editing === 'new' ? 'new' : editing.id}
            source={editing === 'new' ? null : editing}
            prefill={prefill}
            onClose={() => setEditing(null)}
          />
        )}
      </AnimatePresence>

      {sources.isLoading ? (
        <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-20" />)}</div>
      ) : !sources.data?.length ? (
        <Empty
          icon={<Rss className="size-6" />}
          title="Add your first source"
          action={
            <Button
              variant="primary"
              tip={{ title: 'Add source', description: 'Follow your first RSS feed or news website.' }}
              onClick={() => setEditing('new')}
            >
              Add source
            </Button>
          }
        >
          Start with a few free US feeds from the suggestions below. Or scan the free public feeds above and write a story right away.
        </Empty>
      ) : (
        <Card className="divide-y divide-line-soft overflow-hidden">
          {sources.data.map((s) => (
            <div key={s.id} className={clsx('flex flex-wrap items-center gap-4 px-5 py-4', !s.active && 'opacity-55')}>
              <div className="grid size-10 shrink-0 place-items-center rounded-lg bg-panel-2 text-muted">
                {s.type === 'rss' ? <Rss className="size-4" /> : <Globe className="size-4" />}
              </div>
              <Tip tip={{ title: `Edit ${s.name}`, description: 'Inspect feed configuration, test live extraction, or delete this source.' }}>
                <button className="min-w-0 flex-1 text-left" onClick={() => { setPrefill(null); setEditing(s) }}>
                  <div className="flex items-center gap-2">
                    <span className="font-medium hover:text-accent">{s.name}</span>
                    <span className="rounded bg-panel-2 px-1.5 py-0.5 text-[0.6875rem] text-muted">{s.category}</span>
                  </div>
                  <div className="mt-0.5 truncate font-mono text-[0.6875rem] text-faint">{host(s.url)} · every {s.fetch_interval_min} min · {s.articles_count} articles read</div>
                </button>
              </Tip>
              <div className="flex w-full items-center gap-4 sm:w-auto">
                <div className="min-w-0 flex-1 text-right sm:w-64 sm:flex-none">
                  <div className="flex items-center justify-end gap-2 text-xs text-muted">
                    <HealthDot health={s.health} />
                    {s.health === 'ok' ? 'Healthy' : s.health === 'unknown' ? 'Not fetched yet' : s.health === 'warning' ? 'Temporary problem' : 'Failing'}
                    <span className="text-faint">· {ago(s.last_fetched_at)}</span>
                  </div>
                  {s.last_error && (
                    <Tip tip={{ title: 'Last fetch error', description: s.last_error }}>
                      <p className="mt-0.5 truncate text-[0.6875rem] text-danger/80">{s.last_error}</p>
                    </Tip>
                  )}
                </div>
                <Toggle
                  checked={s.active}
                  label={`${s.active ? 'Pause' : 'Resume'} ${s.name}`}
                  tip={{
                    title: s.active ? `Pause ${s.name}` : `Resume ${s.name}`,
                    description: s.active ? 'Stop automatic hourly pulls from this source.' : 'Resume automatic hourly pulls from this source.',
                  }}
                  onChange={(v) => update.mutate({ id: s.id, body: { active: v } })}
                />
              </div>
            </div>
          ))}
        </Card>
      )}

      <Suggestions existing={sources.data ?? []} onPick={(s) => { setPrefill(s); setEditing('new'); window.scrollTo({ top: 0, behavior: 'smooth' }) }} />
    </div>
  )
}

function SourceForm({ source, prefill, onClose }: { source: Source | null; prefill: SourceInput | null; onClose: () => void }) {
  const qc = useQueryClient()
  const init = source ?? prefill
  const [form, setForm] = useState<SourceInput>({
    name: init?.name ?? '',
    type: init?.type ?? 'rss',
    url: init?.url ?? '',
    category: init?.category ?? 'US',
    fetch_interval_min: init?.fetch_interval_min ?? 60,
    selectors: init?.selectors ?? null,
  })
  const [test, setTest] = useState<SourceTest | null>(null)
  const set = <K extends keyof SourceInput>(k: K, v: SourceInput[K]) => {
    setForm((f) => ({ ...f, [k]: v }))
    if (k === 'url' || k === 'type' || k === 'selectors') setTest(null)
  }

  const runTest = useMutation({
    mutationFn: () => api.testSource({ type: form.type, url: form.url, selectors: form.selectors }),
    onSuccess: (r) => {
      setTest(r)
      if (r.ok && !form.name && r.feed_title) setForm((f) => ({ ...f, name: r.feed_title ?? '' }))
    },
    onError: (e: Error) => toast.error("Test didn't run", { description: e.message }),
  })
  const confirm = useConfirm()
  const refreshLists = () => {
    qc.invalidateQueries({ queryKey: ['sources'] })
    qc.invalidateQueries({ queryKey: ['dashboard'] })
  }
  const saveM = useMutation({
    mutationFn: () => (source ? api.updateSource(source.id, form) : api.createSource(form)),
    onSuccess: (s) => {
      toast.success(source ? 'Source updated' : 'Source added', { description: s.name })
      refreshLists()
      onClose()
    },
    onError: (e: Error) => toast.error("Source wasn't saved", { description: e.message }),
  })
  const del = useMutation({
    mutationFn: () => api.deleteSource(source!.id),
    onSuccess: () => {
      toast.success('Source deleted', { description: source?.name })
      refreshLists()
      qc.invalidateQueries({ queryKey: ['stories'] })
      qc.invalidateQueries({ queryKey: ['articles'] })
      onClose()
    },
    onError: (e: Error) => toast.error("Source wasn't deleted", { description: e.message }),
  })
  const pause = useMutation({
    mutationFn: () => api.updateSource(source!.id, { active: false }),
    onSuccess: () => {
      toast.success('Source paused', { description: `${source?.name} won't be checked until you resume it.` })
      refreshLists()
      onClose()
    },
    onError: (e: Error) => toast.error("Source wasn't paused", { description: e.message }),
  })
  const askDelete = async () => {
    if (!source) return
    const ok = await confirm({
      tone: 'danger',
      title: `Delete ${source.name}?`,
      body: (
        <>
          <p>This removes the source and every article fetched from it. Drafts already written stay in the queue, but they lose their link to this outlet.</p>
          {source.active && <p>To stop new articles without losing anything, pause the source instead.</p>}
        </>
      ),
      confirmLabel: 'Delete source',
      alternative: source.active ? { label: 'Pause instead', onSelect: () => pause.mutate() } : undefined,
    })
    if (ok) del.mutate()
  }

  return (
    <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} exit={{ opacity: 0, height: 0 }} className="mb-6 overflow-hidden">
      <Card className="border-line p-6">
        <div className="flex items-center justify-between">
          <h2 className="display text-2xl font-semibold">{source ? `Edit ${source.name}` : 'Add a source'}</h2>
          <Tip tip={{ title: 'Close editor', description: 'Dismiss the source editor without saving.' }}>
            <button aria-label="Close" onClick={onClose} className="rounded-lg p-1.5 text-muted hover:bg-panel-2 hover:text-ink"><X className="size-5" /></button>
          </Tip>
        </div>
        <div className="mt-6 grid gap-6 lg:grid-cols-2">
          <div className="space-y-4">
            <Field label="Feed or website URL" hint={form.type === 'website' ? 'We look for an RSS link, a news sitemap, a WordPress wp-json endpoint, or article links on the page.' : undefined}>
              <Input value={form.url} onChange={(e) => set('url', e.target.value)} placeholder="https://feeds.npr.org/1001/rss.xml" autoFocus />
            </Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Type">
                <Select
                  value={form.type}
                  onChange={(e) => set('type', e.target.value as SourceType)}
                  tip={{ title: 'Source type', description: 'How NewsAI discovers and reads articles from this URL.' }}
                >
                  {Object.entries(TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </Select>
              </Field>
              <Field label="Category">
                <Select
                  value={form.category}
                  onChange={(e) => set('category', e.target.value)}
                  tip={{ title: 'Default topic', description: 'Assigned topic category for articles collected from this source.' }}
                >
                  {CATEGORIES.map((c) => <option key={c}>{c}</option>)}
                </Select>
              </Field>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Name">
                <Input value={form.name} onChange={(e) => set('name', e.target.value)} placeholder="Filled in by the test" />
              </Field>
              <Field label="Check every">
                <Select
                  value={form.fetch_interval_min}
                  onChange={(e) => set('fetch_interval_min', Number(e.target.value))}
                  tip={{ title: 'Polling interval', description: 'How often automatic collection checks this source for new items.' }}
                >
                  {[30, 60, 120, 240, 720, 1440].map((m) => <option key={m} value={m}>{m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? 's' : ''}`}</option>)}
                </Select>
              </Field>
            </div>
            {form.type === 'website' && (
              <Field label="Article link selector (optional)" hint="CSS selector for headline links on the page, e.g. h3 a. Leave empty to auto-detect.">
                <Input
                  value={form.selectors?.link ?? ''}
                  onChange={(e) => set('selectors', e.target.value ? { link: e.target.value } : null)}
                  placeholder="article h2 a"
                  className="font-mono"
                />
              </Field>
            )}
            <div className="flex flex-wrap items-center gap-2 pt-2">
              <Button
                icon={<FlaskConical className="size-4" />}
                loading={runTest.isPending}
                disabled={!form.url}
                tip={{ title: 'Test source', description: 'Fetch a live preview of headlines from this URL and auto-fill the feed name.' }}
                disabledReason={!form.url ? 'Enter a feed or website URL first.' : undefined}
                onClick={() => runTest.mutate()}
              >
                Test source
              </Button>
              <Button
                variant="primary"
                loading={saveM.isPending}
                disabled={!form.url || !form.name}
                tip={{ title: source ? 'Save changes' : 'Add source', description: source ? 'Update this source configuration.' : 'Save this source and include it in hourly collection.' }}
                disabledReason={!form.url || !form.name ? 'Enter both a URL and a source name.' : undefined}
                onClick={() => saveM.mutate()}
              >
                {source ? 'Save changes' : 'Add source'}
              </Button>
              {source && (
                <Button
                  variant="ghost"
                  className="ml-auto text-danger"
                  icon={<Trash2 className="size-4" />}
                  loading={del.isPending || pause.isPending}
                  tip={{ title: 'Delete source', description: 'Remove this source and its collected raw articles (written drafts stay in the queue).' }}
                  onClick={askDelete}
                >
                  Delete
                </Button>
              )}
            </div>
          </div>
          <TestPreview test={test} loading={runTest.isPending} />
        </div>
      </Card>
    </motion.div>
  )
}

export function TestPreview({ test, loading }: { test: SourceTest | null; loading: boolean }) {
  if (loading) return <div className="space-y-2 rounded-xl border border-line-soft p-4">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-12" />)}</div>
  if (!test)
    return (
      <div className="grid place-items-center rounded-xl border border-dashed border-line p-8 text-center text-sm text-faint">
        <div><FlaskConical className="mx-auto mb-2 size-5" />Run a test to preview the latest articles from this source.</div>
      </div>
    )
  if (!test.ok)
    return (
      <div className="rounded-xl border border-danger/30 bg-danger/5 p-4 text-sm">
        <p className="flex items-center gap-2 font-medium text-danger"><CircleAlert className="size-4" /> No articles found</p>
        <p className="mt-1 text-muted">{test.error}</p>
      </div>
    )
  return (
    <div className="rounded-xl border border-success/25 bg-success/[0.04]">
      <div className="flex items-center justify-between border-b border-line-soft px-4 py-2.5">
        <span className="text-sm text-success">Found {test.items.length} articles</span>
        <span className="font-mono text-[0.6875rem] text-faint">via {test.method}{test.feed_url ? ` · ${host(test.feed_url)}` : ''}</span>
      </div>
      <ul className="max-h-80 divide-y divide-line-soft overflow-y-auto">
        {test.items.map((i) => (
          <li key={i.url} className="flex gap-3 px-4 py-2.5">
            {i.image_url && <SafeImg src={i.image_url} alt="" className="size-10 shrink-0 rounded object-cover" loading="lazy" />}
            <div className="min-w-0">
              <a href={i.url} target="_blank" rel="noreferrer" className="line-clamp-1 text-sm hover:text-accent">{i.title}</a>
              <p className="line-clamp-1 text-xs text-faint">{i.summary ?? i.url}</p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Suggestions({ existing, onPick }: { existing: Source[]; onPick: (s: SourceInput) => void }) {
  const q = useQuery({ queryKey: ['suggested'], queryFn: api.suggestedSources })
  const have = new Set(existing.map((s) => s.url))
  const items = (q.data ?? []).filter((s) => !have.has(s.url))
  if (!items.length) return null
  return (
    <section className="mt-10">
      <div className="flex items-center gap-2"><Sparkles className="size-4 text-accent" /><Eyebrow>Free US sources to start with</Eyebrow></div>
      <p className="mt-1 text-sm text-faint">Includes US government public-domain feeds and Creative Commons / WordPress outlets. Photos grabbed from source feeds stay marked reference until you verify their credits. Feed URLs change, so test before adding.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {items.map((s) => (
          <Tip key={s.url} tip={{ title: `Prefill ${s.name}`, description: 'Load this feed into the form above to test and follow it.' }}>
            <button onClick={() => onPick(s)} className="group rounded-xl border border-line-soft bg-panel/60 p-4 text-left transition-colors hover:border-accent/40">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium group-hover:text-accent">{s.name}</span>
                <Plus className="size-4 text-faint group-hover:text-accent" />
              </div>
              <span className="mt-1 block truncate font-mono text-[0.6875rem] text-faint">{s.category} · {host(s.url)}</span>
            </button>
          </Tip>
        ))}
      </div>
    </section>
  )
}
