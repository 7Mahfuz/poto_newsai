import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowLeft,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  FileDown,
  ImageOff,
  Pencil,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import { useMemo, useState } from 'react'
import Markdown from 'react-markdown'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Card, Chip, Eyebrow, Input, OriginalityMeter, SafeImg, Select, Skeleton, StatusPill, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { CATEGORY_NAMES, categoryMeta } from '../lib/categories'
import { useConfirm } from '../lib/confirm'
import { ago, host, pct } from '../lib/format'
import { alpha, inkFor } from '../lib/ink'
import { DEFAULT_OVERLAP_THRESHOLD } from '../lib/types'
import type { ArticleDetail, ImageCandidate, RawArticleDetail } from '../lib/types'

export function Review() {
  const id = Number(useParams().id)
  const q = useQuery({ queryKey: ['article', id], queryFn: () => api.article(id) })
  if (q.error) return <p className="text-danger">Couldn't load this draft: {q.error.message}</p>
  if (!q.data) return <ReviewSkeleton />
  return <ReviewDesk key={q.data.id + q.data.updated_at} article={q.data} />
}

function ReviewDesk({ article }: { article: ArticleDetail }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [hoverSource, setHoverSource] = useState<number | null>(null)
  const [hoverClaim, setHoverClaim] = useState<number | null>(null)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState({ headline: article.headline, dek: article.dek ?? '', body_md: article.body_md })

  // Each source gets an ink by its position; claims reference sources by raw-article id.
  const inks = useMemo(() => new Map(article.sources.map((s, i) => [s.id, inkFor(i)])), [article.sources])
  const claimSources = hoverClaim !== null ? article.fact_map?.[hoverClaim]?.source_ids ?? [] : []

  const refresh = (data: ArticleDetail) => {
    qc.setQueryData(['article', data.id], data)
    qc.invalidateQueries({ queryKey: ['articles'] })
    qc.invalidateQueries({ queryKey: ['article-counts'] })
    qc.invalidateQueries({ queryKey: ['dashboard'] })
  }
  const save = useMutation({
    mutationFn: (body: Partial<ArticleDetail>) => api.updateArticle(article.id, body),
    onSuccess: (d) => {
      refresh(d)
      toast.success('Changes saved')
      setEditing(false)
    },
    onError: (e: Error) => toast.error("Changes weren't saved", { description: e.message }),
  })
  const review = useMutation({
    mutationFn: (action: 'approve' | 'reject' | 'publish' | 'reopen') => api.review(article.id, action),
    onSuccess: (d, action) => {
      refresh(d)
      const label = { approve: 'Approved', reject: 'Rejected', publish: 'Marked as published', reopen: 'Moved back to review' }[action]
      toast.success(label, { description: d.headline })
    },
    onError: (e: Error) => toast.error("Status didn't change", { description: e.message }),
  })
  const confirm = useConfirm()
  const remove = useMutation({
    mutationFn: () => api.deleteArticle(article.id),
    onSuccess: () => {
      toast.success('Draft deleted', { description: article.headline })
      qc.removeQueries({ queryKey: ['article', article.id] })
      for (const key of ['articles', 'article-counts', 'dashboard', 'stories']) qc.invalidateQueries({ queryKey: [key] })
      navigate('/queue')
    },
    onError: (e: Error) => toast.error("Draft wasn't deleted", { description: e.message }),
  })

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <Link to="/queue" className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
          <ArrowLeft className="size-4" /> Review queue
        </Link>
        <div className="flex items-center gap-3 font-mono text-[11px] text-faint">
          <StatusPill status={article.status} />
          <span>written {ago(article.created_at)}</span>
          {article.model_used && <span className="hidden md:inline">· {article.model_used} · prompt v{article.prompt_version}</span>}
        </div>
      </div>

      {/* Wide screens: sources | proof | desk. Narrower: sources become a row above the proof. */}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px] 2xl:grid-cols-[300px_minmax(0,1fr)_340px]">
        {/* Sources, each in its own ink */}
        <aside className="lg:col-span-2 2xl:sticky 2xl:top-20 2xl:col-span-1 2xl:max-h-[calc(100vh-6rem)] 2xl:overflow-y-auto 2xl:pr-1">
          <div className="mb-3 flex items-baseline justify-between">
            <Eyebrow>Sources · {article.sources.length}</Eyebrow>
            <span className="text-[11px] text-faint">hover a source or claim to trace it</span>
          </div>
          <div className="grid items-start gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-1">
          {article.sources.map((s) => (
            <SourceCard
              key={s.id}
              source={s}
              ink={inks.get(s.id)!}
              overlap={article.originality_detail?.per_source?.[String(s.id)]}
              threshold={article.originality_detail?.threshold ?? DEFAULT_OVERLAP_THRESHOLD}
              lit={hoverSource === s.id || claimSources.includes(s.id)}
              dim={(hoverSource !== null && hoverSource !== s.id) || (hoverClaim !== null && !claimSources.includes(s.id))}
              onHover={setHoverSource}
            />
          ))}
          </div>
        </aside>

        {/* CENTER: the AI article as a proof */}
        <motion.article
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="min-w-0 overflow-hidden rounded-2xl border border-line-soft bg-proof"
        >
          {article.image_url ? (
            <figure>
              <SafeImg src={article.image_url} alt="" className="aspect-[16/8] w-full object-cover" />
              <figcaption className="border-b border-line-soft px-6 py-2 font-mono text-[11px] text-faint sm:px-10">{article.image_credit}</figcaption>
            </figure>
          ) : (
            <div className="flex items-center gap-2 border-b border-dashed border-line px-6 py-3 text-sm text-faint sm:px-10">
              <ImageOff className="size-4" /> No image chosen yet. Pick one in the Image panel.
            </div>
          )}
          <div className="px-6 py-8 sm:px-10">
            <div className="flex items-center justify-between gap-3">
              <TopicPicker value={article.category} onChange={(category) => save.mutate({ category })} />
              {!editing ? (
                <Button size="sm" variant="ghost" icon={<Pencil className="size-3.5" />} onClick={() => setEditing(true)}>
                  Edit text
                </Button>
              ) : (
                <div className="flex gap-2">
                  <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setDraft({ headline: article.headline, dek: article.dek ?? '', body_md: article.body_md }) }}>
                    Cancel
                  </Button>
                  <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate(draft)}>Save changes</Button>
                </div>
              )}
            </div>

            {editing ? (
              <div className="mt-4 space-y-3">
                <Input value={draft.headline} onChange={(e) => setDraft({ ...draft, headline: e.target.value })} className="display h-auto py-2 text-2xl font-bold" aria-label="Headline" />
                <Input value={draft.dek} onChange={(e) => setDraft({ ...draft, dek: e.target.value })} placeholder="Subheadline" aria-label="Subheadline" />
                <Textarea value={draft.body_md} onChange={(e) => setDraft({ ...draft, body_md: e.target.value })} rows={22} className="font-serif text-[17px]" aria-label="Article body (Markdown)" />
              </div>
            ) : (
              <>
                <h1 className="display mt-3 text-3xl font-bold leading-[1.05] sm:text-[2.6rem]">{article.headline}</h1>
                {article.dek && <p className="mt-4 font-serif text-xl italic leading-snug text-muted">{article.dek}</p>}
                <div className="prose dark:prose-invert mt-8 max-w-none font-serif text-[18px] leading-[1.75] prose-p:text-ink/90 prose-headings:font-display prose-headings:tracking-tight prose-a:text-accent prose-strong:text-ink prose-blockquote:border-accent/60">
                  <Markdown>{article.body_md}</Markdown>
                </div>
                <p className="mt-8 border-t border-line-soft pt-4 text-sm text-faint">
                  Based on reporting from {article.sources.map((s) => s.source.name).join(', ')}.
                </p>
              </>
            )}
          </div>

          {article.fact_map && article.fact_map.length > 0 && (
            <section className="border-t border-line-soft bg-panel/40 px-6 py-6 sm:px-10">
              <div className="flex items-baseline justify-between">
                <Eyebrow>Provenance · where each claim came from</Eyebrow>
              </div>
              <ul className="mt-4 space-y-1">
                {article.fact_map.map((c, i) => {
                  const lit = hoverClaim === i || (hoverSource !== null && c.source_ids.includes(hoverSource))
                  const dim = (hoverSource !== null && !c.source_ids.includes(hoverSource)) || (hoverClaim !== null && hoverClaim !== i)
                  return (
                    <li
                      key={i}
                      onMouseEnter={() => setHoverClaim(i)}
                      onMouseLeave={() => setHoverClaim(null)}
                      className={clsx('flex gap-3 rounded-lg px-3 py-2 text-sm transition-all duration-200', lit && 'bg-panel-2', dim && 'opacity-35')}
                    >
                      <span className="mt-1 flex shrink-0 gap-1">
                        {c.source_ids.length === 0 && <span className="size-2.5 rounded-full border border-danger" title="No source cited" />}
                        {c.source_ids.map((sid) => (
                          <span key={sid} className="size-2.5 rounded-full" style={{ background: inks.get(sid) ?? 'var(--c-faint)' }} />
                        ))}
                      </span>
                      <span className={clsx('leading-relaxed', lit ? 'text-ink' : 'text-muted')}>{c.claim}</span>
                    </li>
                  )
                })}
              </ul>
            </section>
          )}
        </motion.article>

        {/* RIGHT: desk notes and decisions */}
        <aside className="space-y-4">
          <Decision article={article} pending={review.isPending} deleting={remove.isPending} onReview={(a) => review.mutate(a)} onDelete={async () => {
            const ok = await confirm({
              tone: 'danger',
              title: 'Delete this draft?',
              body: <p>The story stays in Stories, so you can write a fresh draft from it later. Your edits and notes on this draft are lost.</p>,
              confirmLabel: 'Delete draft',
            })
            if (ok) remove.mutate()
          }} />
          <Regenerate article={article} onDone={refresh} />
          <Checks article={article} inks={inks} />
          <Card className="p-5">
            <Eyebrow>Summary</Eyebrow>
            <p className="mt-2 text-sm leading-relaxed text-muted">{article.summary}</p>
            {article.key_points && article.key_points.length > 0 && (
              <ul className="mt-4 space-y-2">
                {article.key_points.map((k, i) => (
                  <li key={i} className="flex gap-2.5 text-sm leading-snug">
                    <span className="mt-[7px] size-1.5 shrink-0 rounded-full bg-accent" />
                    {k}
                  </li>
                ))}
              </ul>
            )}
            {article.tags && (
              <div className="mt-4 flex flex-wrap gap-1.5">{article.tags.map((t) => <Chip key={t}>#{t}</Chip>)}</div>
            )}
          </Card>
          <ImagePicker article={article} onPick={(c) => save.mutate({ image_url: c.url, image_credit: c.credit })} />
          <Feedback article={article} onSave={(body) => save.mutate(body)} />
        </aside>
      </div>
    </div>
  )
}

/** The article's topic, shown as an accent label that opens a topic list. */
function TopicPicker({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const Icon = categoryMeta(value).icon
  return (
    <label className="relative inline-flex cursor-pointer items-center gap-1.5 rounded-md px-1.5 py-1 font-mono text-[11px] uppercase tracking-[0.14em] text-accent hover:bg-accent/10" title="Change topic">
      <Icon className="size-3.5" />
      {value}
      <ChevronDown className="size-3" />
      <select
        aria-label="Topic"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="absolute inset-0 cursor-pointer opacity-0"
      >
        {CATEGORY_NAMES.map((c) => <option key={c}>{c}</option>)}
      </select>
    </label>
  )
}

function SourceCard({
  source,
  ink,
  overlap,
  threshold,
  lit,
  dim,
  onHover,
}: {
  source: RawArticleDetail
  ink: string
  overlap?: { overlap: number; copied_runs: string[] }
  threshold: number
  lit: boolean
  dim: boolean
  onHover: (id: number | null) => void
}) {
  const [open, setOpen] = useState(false)
  const facts = source.facts?.facts ?? []
  return (
    <div
      onMouseEnter={() => onHover(source.id)}
      onMouseLeave={() => onHover(null)}
      className={clsx('rounded-xl border bg-panel transition-all duration-200', dim && 'opacity-40')}
      style={{ borderColor: lit ? ink : 'var(--color-line-soft)', boxShadow: lit ? `0 0 0 1px ${ink}, 0 10px 30px -12px ${alpha(ink, 0.5)}` : undefined }}
    >
      <div className="p-4">
        <div className="flex items-center gap-2">
          <span className="size-2.5 rounded-full" style={{ background: ink }} />
          <span className="text-[13px] font-semibold" style={{ color: ink }}>{source.source.name}</span>
          <span className="ml-auto font-mono text-[10px] text-faint">{ago(source.published_at ?? source.fetched_at)}</span>
        </div>
        <a href={source.url} target="_blank" rel="noreferrer" className="group mt-2 block text-sm leading-snug hover:text-accent">
          {source.title}
          <ExternalLink className="ml-1 inline size-3 opacity-50 group-hover:opacity-100" />
        </a>
        <div className="mt-2 flex items-center justify-between font-mono text-[10px] text-faint">
          <span>{host(source.url)}</span>
          {overlap && (
            <span className={clsx(overlap.overlap > threshold ? 'text-danger' : overlap.overlap > threshold / 2 ? 'text-accent' : 'text-success')}>
              {pct(overlap.overlap)} wording overlap
            </span>
          )}
        </div>
      </div>
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between border-t border-line-soft px-4 py-2 text-xs text-muted hover:text-ink"
      >
        Fact sheet · {facts.length} facts
        <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <div className="space-y-3 border-t border-line-soft px-4 py-3 text-xs leading-relaxed text-muted">
          <ul className="space-y-1.5">
            {facts.map((f, i) => <li key={i} className="flex gap-2"><span style={{ color: ink }}>›</span>{f}</li>)}
          </ul>
          {source.facts?.quotes && source.facts.quotes.length > 0 && (
            <div className="space-y-1.5">
              {source.facts.quotes.map((q, i) => (
                <p key={i} className="border-l-2 pl-2 italic" style={{ borderColor: ink }}>“{q.text}” — {q.speaker}</p>
              ))}
            </div>
          )}
          {overlap && overlap.copied_runs.length > 0 && (
            <div>
              <p className="font-medium text-danger">Wording shared with this source:</p>
              {overlap.copied_runs.map((r, i) => <p key={i} className="mt-1 rounded bg-danger/10 px-2 py-1 font-mono text-[10px] text-danger">…{r}…</p>)}
            </div>
          )}
          <details className="text-faint">
            <summary className="cursor-pointer hover:text-muted">Original text excerpt</summary>
            <p className="mt-2 whitespace-pre-line">{(source.text ?? source.feed_summary ?? '').slice(0, 1200)}…</p>
          </details>
        </div>
      )}
    </div>
  )
}

function Decision({ article, pending, deleting, onReview, onDelete }: { article: ArticleDetail; pending: boolean; deleting: boolean; onReview: (a: 'approve' | 'reject' | 'publish' | 'reopen') => void; onDelete: () => void }) {
  return (
    <Card className="p-5">
      <Eyebrow>Decision</Eyebrow>
      {article.status === 'draft' && (
        <div className="mt-3 grid grid-cols-2 gap-2">
          <Button variant="success" loading={pending} icon={<Check className="size-4" />} onClick={() => onReview('approve')}>Approve</Button>
          <Button variant="danger" disabled={pending} icon={<X className="size-4" />} onClick={() => onReview('reject')}>Reject</Button>
        </div>
      )}
      {article.status === 'approved' && (
        <div className="mt-3 space-y-2">
          <Button variant="primary" className="w-full" loading={pending} onClick={() => onReview('publish')}>Mark as published</Button>
          <Button variant="ghost" className="w-full" size="sm" onClick={() => onReview('reopen')}>Move back to review</Button>
        </div>
      )}
      {(article.status === 'rejected' || article.status === 'published') && (
        <div className="mt-3">
          <Button variant="outline" className="w-full" loading={pending} onClick={() => onReview('reopen')}>Move back to review</Button>
        </div>
      )}
      <div className="mt-3 flex items-center justify-between border-t border-line-soft pt-3">
        <div className="flex gap-1">
          <ExportButton id={article.id} format="md" />
          <ExportButton id={article.id} format="json" />
        </div>
        <button onClick={onDelete} disabled={deleting} className="whitespace-nowrap text-xs text-faint hover:text-danger disabled:opacity-50">{deleting ? 'Deleting…' : 'Delete'}</button>
      </div>
    </Card>
  )
}

function ExportButton({ id, format }: { id: number; format: 'md' | 'json' }) {
  return (
    <Button
      size="sm"
      variant="ghost"
      icon={format === 'md' ? <Copy className="size-3.5" /> : <FileDown className="size-3.5" />}
      onClick={async () => {
        try {
          const text = await api.exportArticle(id, format)
          if (format === 'md') {
            await navigator.clipboard.writeText(text)
            toast.success('Markdown copied to clipboard')
          } else {
            const url = URL.createObjectURL(new Blob([text], { type: 'application/json' }))
            const a = Object.assign(document.createElement('a'), { href: url, download: `article-${id}.json` })
            a.click()
            URL.revokeObjectURL(url)
          }
        } catch (e) {
          toast.error('Export failed', { description: (e as Error).message })
        }
      }}
    >
      {format === 'md' ? 'Copy Markdown' : 'JSON'}
    </Button>
  )
}

function Regenerate({ article, onDone }: { article: ArticleDetail; onDone: (d: ArticleDetail) => void }) {
  const [tone, setTone] = useState('neutral')
  const [note, setNote] = useState('')
  const regen = useMutation({
    mutationFn: () => api.regenerate(article.id, tone, note || undefined),
    onSuccess: (d) => {
      onDone(d)
      toast.success('Draft rewritten', { description: d.headline })
    },
    onError: (e: Error) => toast.error("Draft wasn't rewritten", { description: e.message }),
  })
  return (
    <Card className="p-5">
      <Eyebrow>Rewrite with AI</Eyebrow>
      <div className="mt-3 space-y-2">
        <Select value={tone} onChange={(e) => setTone(e.target.value)} aria-label="Style">
          <option value="neutral">Neutral news story</option>
          <option value="explanatory">Explainer (why it matters)</option>
          <option value="brief">Brief (250–350 words)</option>
          <option value="detailed">Detailed (600–800 words)</option>
        </Select>
        <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to the writer (optional)" maxLength={500} />
        <Button className="w-full" loading={regen.isPending} icon={<RefreshCw className="size-4" />} onClick={() => regen.mutate()}>
          {regen.isPending ? 'Rewriting…' : 'Rewrite draft'}
        </Button>
      </div>
    </Card>
  )
}

function Checks({ article, inks }: { article: ArticleDetail; inks: Map<number, string> }) {
  const sources = article.sources
  const fc = article.fact_check
  const verdict = fc?.verdict ?? 'unknown'
  const V = {
    pass: { icon: ShieldCheck, cls: 'text-success', label: 'Every claim traced to a source' },
    warn: { icon: ShieldAlert, cls: 'text-accent', label: 'Minor issues to check' },
    fail: { icon: ShieldAlert, cls: 'text-danger', label: 'Unsupported or contradicted claims' },
    unknown: { icon: ShieldQuestion, cls: 'text-faint', label: 'Fact check not available' },
  }[verdict]
  const od = article.originality_detail
  const threshold = od?.threshold ?? DEFAULT_OVERLAP_THRESHOLD
  return (
    <Card className="p-5">
      <Eyebrow>Checks</Eyebrow>
      <div className="mt-3 space-y-4">
        <div>
          <div className="flex items-center justify-between">
            <span className="text-sm">Original wording</span>
            <OriginalityMeter score={article.originality_score} />
          </div>
          <p className="mt-1 text-xs text-faint">
            {od?.flagged ? 'Too close to a source. Rewrite before approving.' : 'No long passages copied from any source.'}
            {od?.rewritten && ' Auto-rewritten once by the originality check.'}
          </p>
          {od?.per_source && (
            <ul className="mt-3 space-y-1.5">
              {sources.map((s) => {
                const v = od.per_source[String(s.id)]
                if (!v) return null
                return (
                  <li key={s.id} className="flex items-center gap-2 text-xs">
                    <span className="size-2 shrink-0 rounded-full" style={{ background: inks.get(s.id) }} />
                    <span className="min-w-0 flex-1 truncate text-muted">{s.source.name}</span>
                    <span className={clsx('font-mono', v.overlap > threshold ? 'text-danger' : 'text-faint')}>{pct(v.overlap)} shared</span>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
        <div className="border-t border-line-soft pt-4">
          <div className={clsx('flex items-center gap-2 text-sm', V.cls)}>
            <V.icon className="size-4" /> {V.label}
          </div>
          {fc?.unsupported && fc.unsupported.length > 0 && (
            <ul className="mt-2 space-y-2">
              {fc.unsupported.map((u, i) => (
                <li key={i} className="rounded-lg bg-panel-2 p-2.5 text-xs">
                  <p className="text-ink">{u.claim}</p>
                  <p className="mt-1 text-faint">{u.reason}</p>
                </li>
              ))}
            </ul>
          )}
          {fc?.notes && <p className="mt-2 text-xs text-faint">{fc.notes}</p>}
        </div>
      </div>
    </Card>
  )
}

function ImagePicker({ article, onPick }: { article: ArticleDetail; onPick: (c: ImageCandidate) => void }) {
  const candidates = article.image_candidates ?? []
  const confirm = useConfirm()
  return (
    <Card className="p-5">
      <Eyebrow>Image</Eyebrow>
      {candidates.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No image candidates found. Set PEXELS_API_KEY, UNSPLASH_ACCESS_KEY or BOT_CONTACT (Wikimedia) in .env.</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-3 gap-2">
            {candidates.map((c) => {
              const active = c.url === article.image_url
              return (
                <button
                  key={c.url}
                  title={`${c.credit}${c.license ? ` · ${c.license}` : ''}`}
                  onClick={async () => {
                    if (!c.safe) {
                      const ok = await confirm({
                        tone: 'danger',
                        title: "Use the outlet's own photo?",
                        body: (
                          <>
                            <p>This image comes from {host(c.url)} and is most likely copyrighted. Publishing it without a licence can lead to takedown or damages claims.</p>
                            <p>Only use it if your newsroom has rights to it (for example, a wire subscription).</p>
                          </>
                        ),
                        confirmLabel: 'I have rights, use it',
                        cancelLabel: 'Pick another image',
                      })
                      if (!ok) return
                    }
                    onPick(c)
                  }}
                  className={clsx('group relative aspect-square overflow-hidden rounded-lg border-2 transition-all', active ? 'border-accent' : 'border-transparent hover:border-line')}
                >
                  <SafeImg src={c.thumb ?? c.url} alt="" loading="lazy" className={clsx('size-full object-cover', !c.safe && 'opacity-50 grayscale')} />
                  {!c.safe && <span className="absolute inset-x-0 bottom-0 bg-canvas/85 py-0.5 text-center font-mono text-[9px] uppercase text-danger">reference</span>}
                  {active && <span className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent"><Check className="size-3" /></span>}
                </button>
              )
            })}
          </div>
          <p className="mt-2 text-[11px] text-faint">Free-licensed images first. Faded ones are the outlets' own photos, shown for reference only.</p>
        </>
      )}
    </Card>
  )
}

function Feedback({ article, onSave }: { article: ArticleDetail; onSave: (b: Partial<ArticleDetail>) => void }) {
  const [notes, setNotes] = useState(article.reviewer_notes ?? '')
  return (
    <Card className="p-5">
      <div className="flex items-center justify-between">
        <Eyebrow>Your feedback</Eyebrow>
        <div className="flex gap-1">
          {[1, -1].map((r) => {
            const Icon = r === 1 ? ThumbsUp : ThumbsDown
            return (
              <button
                key={r}
                aria-label={r === 1 ? 'Good draft' : 'Poor draft'}
                onClick={() => onSave({ rating: article.rating === r ? 0 : r })}
                className={clsx('grid size-8 place-items-center rounded-lg transition-colors', article.rating === r ? (r === 1 ? 'bg-success/15 text-success' : 'bg-danger/15 text-danger') : 'text-faint hover:bg-panel-2 hover:text-ink')}
              >
                <Icon className="size-4" />
              </button>
            )
          })}
        </div>
      </div>
      <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} placeholder="Notes for the team or for tuning prompts" className="mt-3 text-[13px]" />
      {notes !== (article.reviewer_notes ?? '') && (
        <Button size="sm" className="mt-2" onClick={() => onSave({ reviewer_notes: notes })}>Save note</Button>
      )}
    </Card>
  )
}

function ReviewSkeleton() {
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="space-y-3"><Skeleton className="h-36" /><Skeleton className="h-36" /></div>
      <Skeleton className="h-[70vh]" />
      <div className="space-y-3"><Skeleton className="h-28" /><Skeleton className="h-48" /></div>
    </div>
  )
}
