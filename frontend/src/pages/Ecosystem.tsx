import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowRight, ArrowUpRight, BookOpenCheck, Combine, EyeOff, Network, PencilLine, Search, Send, Sparkles, X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { ForceGraph } from '../components/ForceGraph'
import type { FGLink, FGNode } from '../components/ForceGraph'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, BlockHeading, Eyebrow, Field, Input, PageHeader, Select, Skeleton } from '../components/ui'
import { useConfirm } from '../lib/confirm'
import { ago, friendlyAiError, plural } from '../lib/format'
import { KIND_STYLE, RELATION_WORDS, mapApi } from '../lib/newsroom'
import type { AskAnswer, AskRecord, EntityDetail, EntityKind, MapStatus } from '../lib/newsroom'

const KINDS = Object.keys(KIND_STYLE) as EntityKind[]
const EXAMPLES = [
  'Which Maryland startups raised money recently?',
  'What has TEDCO funded?',
  'Who are the most connected investors in the region?',
  'Which companies won federal SBIR awards?',
]
const SOURCE_LABEL: Record<string, string> = { post: 'Potomac24 story', article: 'NewsAI draft', signal: 'Public record', opportunity: 'Listing', workspace: 'Event workspace' }
const RECORD_LABEL: Record<AskRecord['type'], string> = { entity: 'Map', post: 'Potomac24', signal: 'Filing / award', listing: 'Listing', draft: 'Draft' }

function KindDot({ kind, className }: { kind: EntityKind; className?: string }) {
  return <span className={clsx('inline-block size-2.5 shrink-0 rounded-full', className)} style={{ background: KIND_STYLE[kind].color }} />
}

function BuildPanel({ status, onBuild, building }: { status: MapStatus | undefined; onBuild: (n: number) => void; building: boolean }) {
  const [count, setCount] = useState(30)
  if (!status) return <Skeleton className="h-24" />
  const running = status.running
  const pct = running && status.total ? Math.round(((status.done ?? 0) / status.total) * 100) : 0
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center gap-3">
        <BookOpenCheck className="size-5 text-accent" />
        <div className="min-w-0 flex-1 text-sm">
          <b>{plural(status.entities, 'entry', 'entries')}</b> and <b>{plural(status.links, 'connection')}</b> from{' '}
          {plural(status.stories_read, 'story', 'stories')} and {plural(Math.max(0, status.records_read - status.stories_read), 'filing, listing or workspace', 'filings, listings and workspaces')}.
          {status.finished_at && !running && <span className="text-faint"> Last read {ago(status.finished_at)}.</span>}
        </div>
        {!running && (
          <div className="flex items-center gap-2">
            <Select value={count} onChange={(e) => setCount(Number(e.target.value))} className="h-8 w-auto text-xs" aria-label="How many stories to read">
              <option value={15}>15 stories</option>
              <option value={30}>30 stories</option>
              <option value={60}>60 stories</option>
              <option value={120}>120 stories</option>
            </Select>
            <Button size="sm" variant="primary" icon={<Sparkles className="size-3.5" />} loading={building} onClick={() => onBuild(count)} tip={{ title: 'Read more stories', description: 'The AI reads the next Potomac24 stories (newest first, skipping event listings) and adds the companies, people and connections they mention. About 5–10 seconds a story; it carries on if you leave the page.', effect: 'ai' }}>
              Read more stories
            </Button>
          </div>
        )}
      </div>
      {running && (
        <div className="mt-3">
          <div className="flex justify-between text-xs text-muted">
            <span className="truncate">{status.step}</span>
            <span className="font-mono">{status.done ?? 0}/{status.total ?? '?'}</span>
          </div>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line">
            <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${Math.max(4, pct)}%` }} />
          </div>
        </div>
      )}
      {!running && status.error && <p className="mt-2 text-xs text-danger">{status.error}</p>}
      {!running && !status.error && (status.errors?.length ?? 0) > 0 && (
        <Tip tip={{ title: 'Some stories were skipped', description: `${status.errors!.slice(0, 4).join(' · ')}. They are tried again next time.` }}>
          <p className="mt-2 w-fit cursor-help text-xs text-faint underline decoration-dotted">{plural(status.errors!.length, 'story was', 'stories were')} skipped (AI busy)</p>
        </Tip>
      )}
    </Card>
  )
}

function Citation({ refId, record }: { refId: string; record: AskRecord | undefined }) {
  if (!record) return <span className="font-condensed text-xs text-faint">[{refId}]</span>
  const chip = (
    <span className="mx-0.5 inline-flex -translate-y-px items-center rounded bg-accent/12 px-1 font-condensed text-xs font-semibold text-accent hover:bg-accent/25">
      {refId}
    </span>
  )
  const tip = { title: record.title, description: `${RECORD_LABEL[record.type]}${record.date ? ` · ${record.date}` : ''}` }
  if (record.url) return <Tip tip={tip}><a href={record.url} target="_blank" rel="noreferrer">{chip}</a></Tip>
  if (record.app) return <Tip tip={tip}><Link to={record.app}>{chip}</Link></Tip>
  return <Tip tip={tip}>{chip}</Tip>
}

function AskBox({ onFocusName }: { onFocusName: (name: string) => void }) {
  const [question, setQuestion] = useState('')
  const [asked, setAsked] = useState<{ q: string; a: AskAnswer } | null>(null)
  const ask = useMutation({
    mutationFn: (q: string) => mapApi.ask(q),
    onSuccess: (a, q) => setAsked({ q, a }),
    onError: (e: Error) => toast.error("Couldn't answer that", { description: friendlyAiError(e.message) }),
  })
  const send = (q: string) => {
    const text = q.trim()
    if (text.length < 4 || ask.isPending) return
    setQuestion(text)
    ask.mutate(text)
  }
  const records = new Map((asked?.a.records ?? []).map((r) => [r.ref, r]))
  // [R3] -> a markdown link the renderer turns into a citation chip.
  const md = (asked?.a.answer ?? '').replace(/\[(R\d+)\]/g, '[$1](#cite-$1)')
  return (
    <Card className="mb-5 overflow-hidden">
      <form
        className="flex items-center gap-2 p-3"
        onSubmit={(e) => {
          e.preventDefault()
          send(question)
        }}
      >
        <Sparkles className="ml-1 size-5 shrink-0 text-accent" />
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask the ecosystem: Which Baltimore startups raised money this fall?"
          className="h-10 min-w-0 flex-1 bg-transparent text-base placeholder:text-faint focus:outline-none"
          maxLength={500}
          aria-label="Ask a question about the ecosystem"
        />
        <Button type="submit" variant="primary" icon={<Send className="size-4" />} loading={ask.isPending} disabled={question.trim().length < 4} disabledReason="Type a question first">
          Ask
        </Button>
      </form>
      {!asked && !ask.isPending && (
        <div className="flex flex-wrap gap-2 border-t border-line-soft px-4 py-3">
          {EXAMPLES.map((q) => (
            <button key={q} type="button" onClick={() => send(q)} className="rounded-pill border border-line px-3 py-1 text-xs text-muted transition-colors hover:border-accent hover:text-accent">
              {q}
            </button>
          ))}
        </div>
      )}
      {ask.isPending && (
        <div className="border-t border-line-soft px-5 py-4 text-sm text-muted">
          <span className="animate-pulse">Searching Potomac24 stories, filings, awards, listings and the map…</span>
        </div>
      )}
      {asked && !ask.isPending && (
        <div className="border-t border-line-soft px-5 py-4">
          <div className="flex items-start justify-between gap-3">
            <Eyebrow>{asked.q}</Eyebrow>
            <button type="button" onClick={() => setAsked(null)} className="rounded p-1 text-faint hover:bg-panel-2 hover:text-ink" aria-label="Close the answer">
              <X className="size-4" />
            </button>
          </div>
          <div className="prose prose-sm mt-2 max-w-none text-ink dark:prose-invert prose-p:my-2 prose-li:my-0.5">
            <ReactMarkdown
              components={{
                a: ({ href, children }) => {
                  const m = href?.match(/^#cite-(R\d+)$/)
                  if (m) return <Citation refId={m[1]} record={records.get(m[1])} />
                  return <a href={href} target="_blank" rel="noreferrer">{children}</a>
                },
                strong: ({ children }) => (
                  <strong className="cursor-pointer decoration-accent/50 decoration-dotted underline-offset-2 hover:underline" onClick={() => onFocusName(String(children))}>
                    {children}
                  </strong>
                ),
              }}
            >
              {md}
            </ReactMarkdown>
          </div>
          {asked.a.records.some((r) => r.cited) && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {asked.a.records.filter((r) => r.cited).map((r) => (
                <span key={r.ref} className="inline-flex max-w-xs items-center gap-1.5 truncate rounded-md bg-panel-2 px-2 py-0.5 text-xs text-muted">
                  <b className="font-condensed text-accent">{r.ref}</b> <span className="truncate">{r.title}</span>
                  {r.url && <a href={r.url} target="_blank" rel="noreferrer" aria-label={`Open ${r.title}`}><ArrowUpRight className="size-3" /></a>}
                </span>
              ))}
            </div>
          )}
          {asked.a.follow_ups.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {asked.a.follow_ups.map((q) => (
                <button key={q} type="button" onClick={() => send(q)} className="inline-flex items-center gap-1 rounded-pill border border-line px-3 py-1 text-xs text-muted hover:border-accent hover:text-accent">
                  <ArrowRight className="size-3" /> {q}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </Card>
  )
}

function EntityPanel({ id, onSelect, onClose }: { id: number; onSelect: (id: number) => void; onClose: () => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const detail = useQuery({ queryKey: ['entity', id], queryFn: () => mapApi.entity(id) })
  const [editing, setEditing] = useState(false)
  const [merging, setMerging] = useState(false)
  const done = (msg: string) => (e: EntityDetail) => {
    toast.success(msg, { description: e.name })
    qc.invalidateQueries({ queryKey: ['ecosystem-graph'] })
    qc.setQueryData(['entity', e.id], e)
    if (e.id !== id) onSelect(e.id)
  }
  const fail = (e: Error) => toast.error("That didn't save", { description: e.message })
  const update = useMutation({ mutationFn: (b: Parameters<typeof mapApi.updateEntity>[1]) => mapApi.updateEntity(id, b), onSuccess: done('Saved'), onError: fail })
  const merge = useMutation({ mutationFn: (into: number) => mapApi.merge(id, into), onSuccess: done('Merged'), onError: fail })

  if (detail.isLoading) return <Skeleton className="h-96" />
  if (!detail.data) return <p className="text-sm text-danger">{(detail.error as Error)?.message ?? 'Not found'}</p>
  const e = detail.data
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start gap-3">
        <span className="mt-1 grid size-9 shrink-0 place-items-center rounded-xl text-sm font-bold text-white" style={{ background: KIND_STYLE[e.kind].color }}>
          {e.name.slice(0, 1).toUpperCase()}
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="display text-xl font-semibold leading-tight">{e.name}</h2>
          <p className="text-xs text-faint">
            {KIND_STYLE[e.kind].label}{e.location ? ` · ${e.location}` : ''} · {plural(e.mentions, 'record')}
          </p>
        </div>
        <button type="button" onClick={onClose} className="rounded p-1 text-faint hover:bg-panel-2 hover:text-ink" aria-label="Close">
          <X className="size-4" />
        </button>
      </div>
      {e.description && <p className="mt-3 text-sm text-muted">{e.description}</p>}

      {editing ? (
        <EditForm e={e} saving={update.isPending} onCancel={() => setEditing(false)} onSave={(b) => update.mutate(b, { onSuccess: () => setEditing(false) })} />
      ) : merging ? (
        <MergeForm e={e} saving={merge.isPending} onCancel={() => setMerging(false)} onMerge={(into) => merge.mutate(into, { onSuccess: () => setMerging(false) })} />
      ) : (
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Button size="sm" variant="ghost" icon={<PencilLine className="size-3.5" />} onClick={() => setEditing(true)} tip={{ title: 'Fix the name or kind', description: 'The old name keeps pointing here, so the map never splits it again.' }}>Edit</Button>
          <Button size="sm" variant="ghost" icon={<Combine className="size-3.5" />} onClick={() => setMerging(true)} tip={{ title: 'Merge a duplicate', description: 'Combine this entry with another that is the same (for example a name and its acronym).' }}>Merge</Button>
          <Button
            size="sm"
            variant="ghost"
            icon={<EyeOff className="size-3.5" />}
            tip={{ title: 'Hide from the map', description: 'For something that is not part of the ecosystem (a news outlet, a generic term).' }}
            onClick={async () => {
              if (await confirm({ title: `Hide “${e.name}” from the map?`, body: 'Its records stay; it just isn’t drawn. It won’t come back when more stories are read.', confirmLabel: 'Hide' })) {
                update.mutate({ hidden: true }, { onSuccess: () => onClose() })
              }
            }}
          >
            Hide
          </Button>
        </div>
      )}

      <div className="mt-5 min-h-0 flex-1 space-y-5 overflow-y-auto pr-1">
        {e.connections.length > 0 && (
          <section>
            <BlockHeading>Connections · {e.connections.length}</BlockHeading>
            <ul className="mt-2 space-y-1.5">
              {e.connections.slice(0, 40).map((c) => (
                <li key={`${c.id}-${c.relation}-${c.outgoing}`}>
                  <button type="button" onClick={() => onSelect(c.id)} className="group flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-panel-2">
                    <KindDot kind={c.kind} className="mt-1.5" />
                    <span className="min-w-0 flex-1">
                      <span className="text-faint">{(RELATION_WORDS[c.relation] ?? RELATION_WORDS.related)[c.outgoing ? 0 : 1]} </span>
                      <span className="font-medium group-hover:text-accent">{c.name}</span>
                      {c.count > 1 && <span className="ml-1 font-condensed text-xs text-faint">×{c.count}</span>}
                      {c.evidence[0] && <span className="block truncate text-xs text-faint">{c.evidence[0]}</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        <section>
          <BlockHeading>Timeline · {e.timeline.length}</BlockHeading>
          <ol className="relative mt-3 space-y-3 border-l border-line pl-4">
            {e.timeline.map((t) => (
              <li key={`${t.source_type}-${t.source_id}`} className="relative">
                <span className="absolute -left-[21px] top-1.5 size-2.5 rounded-full border-2 border-panel bg-accent" />
                <p className="font-condensed text-xs uppercase tracking-wide text-faint">{t.date ?? 'undated'} · {SOURCE_LABEL[t.source_type] ?? t.source_type}</p>
                {t.url ? (
                  <a href={t.url} target="_blank" rel="noreferrer" className="text-sm font-medium hover:text-accent hover:underline">{t.title} <ArrowUpRight className="inline size-3" /></a>
                ) : t.app ? (
                  <Link to={t.app} className="text-sm font-medium hover:text-accent hover:underline">{t.title}</Link>
                ) : (
                  <p className="text-sm font-medium">{t.title}</p>
                )}
                {t.role && t.role !== t.title && <p className="text-xs text-muted">{t.role}</p>}
              </li>
            ))}
          </ol>
        </section>
      </div>
    </div>
  )
}

function EditForm({ e, saving, onSave, onCancel }: { e: EntityDetail; saving: boolean; onSave: (b: { name: string; kind: EntityKind; description: string }) => void; onCancel: () => void }) {
  const [name, setName] = useState(e.name)
  const [kind, setKind] = useState<EntityKind>(e.kind)
  const [description, setDescription] = useState(e.description ?? '')
  return (
    <div className="mt-3 space-y-3 rounded-xl border border-line-soft p-3">
      <Field label="Name"><Input value={name} onChange={(x) => setName(x.target.value)} maxLength={300} /></Field>
      <Field label="Kind">
        <Select value={kind} onChange={(x) => setKind(x.target.value as EntityKind)}>
          {KINDS.map((k) => <option key={k} value={k}>{KIND_STYLE[k].label}</option>)}
        </Select>
      </Field>
      <Field label="Description"><Input value={description} onChange={(x) => setDescription(x.target.value)} maxLength={500} /></Field>
      <div className="flex justify-end gap-2">
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button size="sm" variant="primary" loading={saving} disabled={!name.trim()} disabledReason="A name is needed" onClick={() => onSave({ name, kind, description })}>Save</Button>
      </div>
    </div>
  )
}

function MergeForm({ e, saving, onMerge, onCancel }: { e: EntityDetail; saving: boolean; onMerge: (into: number) => void; onCancel: () => void }) {
  const confirm = useConfirm()
  const [q, setQ] = useState('')
  const results = useQuery({ queryKey: ['entity-search', q], queryFn: () => mapApi.search(q), enabled: q.trim().length >= 2 })
  return (
    <div className="mt-3 space-y-2 rounded-xl border border-line-soft p-3">
      <p className="text-xs text-muted">Merge “{e.name}” into the entry that should stay. Its connections and records move there.</p>
      <Input value={q} onChange={(x) => setQ(x.target.value)} placeholder="Search the entry to keep" autoFocus />
      <ul className="max-h-40 overflow-y-auto">
        {(results.data ?? []).filter((r) => r.id !== e.id).map((r) => (
          <li key={r.id}>
            <button
              type="button"
              disabled={saving}
              onClick={async () => {
                if (await confirm({ title: `Merge into “${r.name}”?`, body: `“${e.name}” disappears; its records and connections move to “${r.name}”, and its name keeps pointing there.`, confirmLabel: 'Merge' })) onMerge(r.id)
              }}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-panel-2"
            >
              <KindDot kind={r.kind} /> <span className="flex-1 truncate">{r.name}</span> <span className="font-condensed text-xs text-faint">{r.mentions}</span>
            </button>
          </li>
        ))}
        {q.trim().length >= 2 && results.data?.length === 0 && <li className="px-2 py-1.5 text-xs text-faint">No match.</li>}
      </ul>
      <div className="flex justify-end"><Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button></div>
    </div>
  )
}

function Legend({ kinds, counts, onToggle, children }: { kinds: Set<EntityKind>; counts: Partial<Record<EntityKind, number>>; onToggle: (k: EntityKind) => void; children?: ReactNode }) {
  return (
    <div>
      <BlockHeading>Show</BlockHeading>
      <ul className="mt-2 space-y-1">
        {KINDS.map((k) => (
          <li key={k}>
            <button type="button" aria-pressed={kinds.has(k)} onClick={() => onToggle(k)} className={clsx('flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-sm transition-opacity hover:bg-panel-2', !kinds.has(k) && 'opacity-40')}>
              <KindDot kind={k} /> <span className="flex-1 text-left">{KIND_STYLE[k].plural}</span>
              <span className="font-condensed text-xs text-faint">{counts[k] ?? 0}</span>
            </button>
          </li>
        ))}
      </ul>
      {children}
    </div>
  )
}

export function Ecosystem() {
  const qc = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [kinds, setKinds] = useState<Set<EntityKind>>(() => new Set(KINDS))
  const [search, setSearch] = useState('')
  const [selected, setSelected] = useState<number | null>(() => Number(params.get('focus')) || null)
  const [focus, setFocus] = useState<{ id: number; at: number } | null>(() => (Number(params.get('focus')) ? { id: Number(params.get('focus')), at: Date.now() } : null))

  const status = useQuery({
    queryKey: ['ecosystem-status'],
    queryFn: mapApi.status,
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })
  const running = status.data?.running ?? false
  const graph = useQuery({ queryKey: ['ecosystem-graph'], queryFn: () => mapApi.graph({ limit: 260 }), refetchInterval: running ? 6000 : false })

  // When reading finishes, show the new entries.
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && !running) {
      qc.invalidateQueries({ queryKey: ['ecosystem-graph'] })
      const added = status.data?.added_entities ?? 0
      if (status.data?.error) toast.error('The map stopped reading', { description: status.data.error })
      else toast.success(added ? `${plural(added, 'new entry', 'new entries')} on the map` : 'Done reading', { description: added ? 'Companies, people and connections from the latest stories.' : 'No new names in those stories.' })
    }
    wasRunning.current = running
  }, [running, qc, status.data])

  const build = useMutation({
    mutationFn: (n: number) => mapApi.build(n, true),
    onSuccess: (s) => qc.setQueryData(['ecosystem-status'], s),
    onError: (e: Error) => toast.error("Reading didn't start", { description: e.message }),
  })

  const nodes = useMemo(() => graph.data?.nodes ?? [], [graph.data])
  const visible = useMemo(() => nodes.filter((n) => kinds.has(n.kind)), [nodes, kinds])
  const fgNodes: FGNode[] = useMemo(() => {
    const q = search.trim().toLowerCase()
    return visible.map((n) => ({ id: n.id, name: n.name, color: KIND_STYLE[n.kind].color, size: n.mentions + n.degree * 1.5, dim: q ? !n.name.toLowerCase().includes(q) : false }))
  }, [visible, search])
  const fgLinks: FGLink[] = useMemo(() => {
    const ids = new Set(visible.map((n) => n.id))
    return (graph.data?.links ?? []).filter((l) => ids.has(l.source) && ids.has(l.target))
  }, [graph.data, visible])

  const select = (id: number | null) => {
    setSelected(id)
    if (id) setParams({ focus: String(id) }, { replace: true })
    else setParams({}, { replace: true })
  }
  const focusOn = (id: number) => {
    select(id)
    setFocus({ id, at: Date.now() })
  }
  const focusName = (name: string) => {
    const n = nodes.find((x) => x.name.toLowerCase() === name.toLowerCase()) ?? nodes.find((x) => x.name.toLowerCase().includes(name.toLowerCase()))
    if (n) focusOn(n.id)
  }
  const searchHits = search.trim().length >= 2 ? visible.filter((n) => n.name.toLowerCase().includes(search.trim().toLowerCase())).slice(0, 8) : []
  const hubs = [...visible].sort((a, b) => b.degree - a.degree).slice(0, 6)
  const empty = graph.data && graph.data.total_entities === 0

  return (
    <div>
      <PageHeader eyebrow="Newsroom · who's who" title={<span className="inline-flex items-center gap-3"><Network className="size-9 text-accent" /> Ecosystem Map</span>}>
        The region's companies, founders, investors, universities, agencies and programs, and how they connect, built from Potomac24's own
        stories, SEC filings, federal awards and listings.
      </PageHeader>

      <AskBox onFocusName={focusName} />
      <div className="mb-5"><BuildPanel status={status.data} onBuild={(n) => build.mutate(n)} building={build.isPending} /></div>

      {graph.isLoading ? (
        <Skeleton className="h-[640px]" />
      ) : empty ? (
        <Empty
          icon={<Network className="size-6" />}
          title="The map is empty"
          action={<Button variant="primary" icon={<Sparkles className="size-4" />} loading={build.isPending || running} onClick={() => build.mutate(30)}>Read the latest 30 stories</Button>}
        >
          The AI reads Potomac24's published stories and lists who is in each one and how they're connected. Filings from Scoop Radar and
          Live funding, pitch and event cards are added too. Start with 30 stories (about 3–5 minutes); you can keep working meanwhile.
        </Empty>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px]">
          <Card className="relative overflow-hidden">
            <ForceGraph nodes={fgNodes} links={fgLinks} selected={selected} focus={focus} onSelect={(id) => select(id)} className="block h-[640px] w-full" />
            <div className="pointer-events-none absolute left-3 top-3 right-3 flex justify-between gap-3">
              <div className="pointer-events-auto relative w-64">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
                <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Find a name" className="h-9 bg-panel/95 pl-9 backdrop-blur" aria-label="Find a name on the map" />
                {searchHits.length > 0 && (
                  <ul className="absolute inset-x-0 top-10 z-10 rounded-xl border border-line bg-panel p-1 shadow-xl">
                    {searchHits.map((n) => (
                      <li key={n.id}>
                        <button type="button" onClick={() => { focusOn(n.id); setSearch('') }} className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-panel-2">
                          <KindDot kind={n.kind} /> <span className="truncate">{n.name}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <span className="pointer-events-auto self-start rounded-lg bg-panel/90 px-2.5 py-1.5 font-condensed text-xs text-faint backdrop-blur">
                {visible.length} of {graph.data?.total_entities ?? 0} shown · scroll to zoom · drag to move
              </span>
            </div>
          </Card>
          <Card className="h-[640px] p-5">
            {selected ? (
              <EntityPanel key={selected} id={selected} onSelect={focusOn} onClose={() => select(null)} />
            ) : (
              <div className="flex h-full flex-col gap-6 overflow-y-auto">
                <Legend kinds={kinds} counts={graph.data?.kinds ?? {}} onToggle={(k) => setKinds((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })} />
                {hubs.length > 0 && (
                  <div>
                    <BlockHeading>Most connected</BlockHeading>
                    <ul className="mt-2 space-y-1">
                      {hubs.map((n) => (
                        <li key={n.id}>
                          <button type="button" onClick={() => focusOn(n.id)} className="flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-panel-2">
                            <KindDot kind={n.kind} /> <span className="flex-1 truncate">{n.name}</span>
                            <span className="font-condensed text-xs text-faint">{n.degree}</span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                <p className="mt-auto text-xs text-faint">Click a dot to see who it's connected to and every story it appears in. Bigger dots appear in more records.</p>
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  )
}
