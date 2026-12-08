import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowLeft,
  Check,
  ChevronDown,
  Copy,
  ExternalLink,
  FileDown,
  FileText,
  ImageOff,
  Pencil,
  RefreshCw,
  Search,
  Sparkles,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react'
import { motion } from 'motion/react'
import { useEffect, useMemo, useState } from 'react'
import Markdown from 'react-markdown'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { SocialPackCard } from '../components/SocialPack'
import { Tip } from '../components/Tooltip'
import { Button, Card, Chip, Eyebrow, Field, Input, OriginalityMeter, SafeImg, Select, Skeleton, StatusPill, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { CATEGORY_NAMES, categoryMeta } from '../lib/categories'
import { useConfirm } from '../lib/confirm'
import { ago, host, pct } from '../lib/format'
import { alpha, inkFor } from '../lib/ink'
import { DEFAULT_OVERLAP_THRESHOLD, reviewRisks } from '../lib/types'
import type { ArticleDetail, HeadlineIdea, ImageCandidate, PolishAction, RawArticleDetail, ReviewAction, ReviewRisk } from '../lib/types'

/** Parts of a transcript pasted on the From transcript page, or Funding / Pitch cards: no web page to link to. */
const isSubmitted = (s: { url: string }) => s.url.startsWith('internal://')
/** A Funding / Pitch competition card the story was written from. */
const isCard = (s: { url: string }) => s.url.startsWith('internal://opportunities/')

export function Review() {
  const id = Number(useParams().id)
  const q = useQuery({ queryKey: ['article', id], queryFn: () => api.article(id) })
  if (q.error) return <p className="text-danger">Couldn't load this draft: {q.error.message}</p>
  if (!q.data) return <ReviewSkeleton />
  // Keyed by id only: saving changes updated_at, and remounting on that threw away unsaved edits,
  // notes and open panels.
  return <ReviewDesk key={q.data.id} article={q.data} />
}

type TextDraft = { headline: string; dek: string; body_md: string; summary: string; key_points: string; tags: string }

const toDraft = (a: ArticleDetail): TextDraft => ({
  headline: a.headline,
  dek: a.dek ?? '',
  body_md: a.body_md,
  summary: a.summary ?? '',
  key_points: (a.key_points ?? []).join('\n'),
  tags: (a.tags ?? []).join(', '),
})

const fromDraft = (d: TextDraft): Partial<ArticleDetail> => ({
  headline: d.headline.trim(),
  dek: d.dek.trim() || null,
  body_md: d.body_md,
  summary: d.summary.trim() || null,
  key_points: d.key_points.split('\n').map((k) => k.trim()).filter(Boolean),
  tags: d.tags.split(',').map((t) => t.trim().replace(/^#/, '')).filter(Boolean),
})

const RISK_TEXT: Record<ReviewRisk, string> = {
  fact_check_failed: 'The fact check found claims that are unsupported or contradict the sources.',
  fact_check_stale: 'The text was edited after the fact check ran, so its result may no longer be accurate.',
  too_close_to_source: 'The wording is too close to one of the source articles.',
}

function ReviewDesk({ article }: { article: ArticleDetail }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [hoverSource, setHoverSource] = useState<number | null>(null)
  const [hoverClaim, setHoverClaim] = useState<number | null>(null)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState<TextDraft>(() => toDraft(article))
  const dirty = editing && JSON.stringify(draft) !== JSON.stringify(toDraft(article))
  const startEditing = () => {
    setDraft(toDraft(article)) // always start from the latest saved text
    setEditing(true)
  }

  // Warn before closing the tab or reloading with unsaved edits.
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  // Each source gets an ink by its position; claims reference sources by raw-article id.
  const inks = useMemo(() => new Map(article.sources.map((s, i) => [s.id, inkFor(i)])), [article.sources])
  const claimSources = hoverClaim !== null ? article.fact_map?.[hoverClaim]?.source_ids ?? [] : []

  const refresh = (data: ArticleDetail) => {
    qc.setQueryData(['article', data.id], data)
    for (const key of ['articles', 'article-counts', 'dashboard', 'stories']) qc.invalidateQueries({ queryKey: [key] })
  }
  // Small field changes (topic, image, rating, notes): stay in edit mode if the editor is in it.
  const save = useMutation({
    mutationFn: (body: Partial<ArticleDetail>) => api.updateArticle(article.id, body),
    onSuccess: (d) => {
      refresh(d)
      toast.success('Changes saved')
    },
    onError: (e: Error) => toast.error("Changes weren't saved", { description: e.message }),
  })
  const saveText = useMutation({
    mutationFn: (body: Partial<ArticleDetail>) => api.updateArticle(article.id, body),
    onSuccess: (d) => {
      refresh(d)
      setEditing(false)
      if (d.fact_check?.stale) toast.success('Text saved', { description: 'Wording was re-checked. Re-run the fact check before approving.' })
      else toast.success('Text saved')
    },
    onError: (e: Error) => toast.error("Text wasn't saved", { description: e.message }),
  })
  const recheck = useMutation({
    mutationFn: () => api.recheck(article.id),
    onSuccess: (d) => {
      refresh(d)
      const v = d.fact_check?.verdict
      if (v === 'pass') toast.success('Checks passed', { description: 'Every claim traced to a source.' })
      else if (v === 'unknown') toast.warning('Fact check unavailable', { description: d.fact_check?.notes })
      else toast.warning('Checks finished with warnings', { description: 'See the Checks panel.' })
    },
    onError: (e: Error) => toast.error("Checks didn't run", { description: e.message }),
  })
  const review = useMutation({
    mutationFn: ({ action, override }: { action: ReviewAction; override?: boolean }) => api.review(article.id, action, { override }),
    onSuccess: (d, { action }) => {
      refresh(d)
      const label = { approve: 'Approved', reject: 'Rejected', publish: 'Marked as published', reopen: 'Moved back to review' }[action]
      toast.success(label, { description: d.headline })
    },
    onError: (e: Error) => toast.error("Status didn't change", { description: e.message }),
  })
  const confirm = useConfirm()
  const decide = async (action: ReviewAction) => {
    const risks = action === 'approve' || action === 'publish' ? reviewRisks(article) : []
    if (!risks.length) return review.mutate({ action })
    const verb = action === 'approve' ? 'Approve' : 'Publish'
    const ok = await confirm({
      tone: 'danger',
      title: `${verb} with open warnings?`,
      body: (
        <>
          <ul className="list-disc space-y-1 pl-5">{risks.map((r) => <li key={r}>{RISK_TEXT[r]}</li>)}</ul>
          <p>If you continue, the override is recorded on this article.</p>
        </>
      ),
      confirmLabel: `${verb} anyway`,
      alternative: risks.includes('fact_check_stale') ? { label: 'Re-run checks first', onSelect: () => recheck.mutate() } : undefined,
    })
    if (ok) review.mutate({ action, override: true })
  }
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
        <Tip tip={{ title: 'Back to review queue', description: 'Return to the drafts queue.' }}>
          <Link to="/queue" className="inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink">
            <ArrowLeft className="size-4" /> Review queue
          </Link>
        </Tip>
        <div className="flex items-center gap-3 font-mono text-[0.6875rem] text-faint">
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
            <span className="text-[0.6875rem] text-faint">hover a source or claim to trace it</span>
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
              <figcaption className="border-b border-line-soft px-6 py-2 font-mono text-[0.6875rem] text-faint sm:px-10">{article.image_credit}</figcaption>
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
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<Pencil className="size-3.5" />}
                  tip={{ title: 'Edit draft text', description: 'Edit the headline, dek, Markdown body, summary, key points, and tags directly.' }}
                  onClick={startEditing}
                >
                  Edit text
                </Button>
              ) : (
                <div className="flex items-center gap-2">
                  {dirty && <span className="hidden text-xs text-accent sm:inline">Unsaved changes</span>}
                  <Button
                    size="sm"
                    variant="ghost"
                    tip={{ title: 'Cancel editing', description: 'Leave edit mode (asks before discarding unsaved edits).' }}
                    onClick={async () => {
                      if (dirty && !(await confirm({ title: 'Discard your edits?', body: <p>Your changes to this draft haven't been saved.</p>, confirmLabel: 'Discard edits', cancelLabel: 'Keep editing', tone: 'danger' }))) return
                      setEditing(false)
                    }}
                  >
                    Cancel
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    loading={saveText.isPending}
                    disabled={!dirty || !draft.headline.trim() || !draft.body_md.trim()}
                    tip={{ title: 'Save text changes', description: 'Save edits and automatically re-score wording originality.' }}
                    disabledReason={!draft.headline.trim() || !draft.body_md.trim() ? 'Headline and body are required.' : !dirty ? 'No unsaved edits yet.' : undefined}
                    onClick={() => saveText.mutate(fromDraft(draft))}
                  >
                    Save changes
                  </Button>
                </div>
              )}
            </div>

            {editing ? (
              <div className="mt-4 space-y-4">
                <Field label="Headline">
                  <Input value={draft.headline} onChange={(e) => setDraft({ ...draft, headline: e.target.value })} className="display h-auto py-2 text-2xl font-bold" maxLength={480} />
                </Field>
                <Field label="Subheadline">
                  <Input value={draft.dek} onChange={(e) => setDraft({ ...draft, dek: e.target.value })} placeholder="One sentence under the headline" />
                </Field>
                <Field label="Body" hint="Markdown: blank line between paragraphs, ## for subheads. Saving re-checks the wording against the sources.">
                  <Textarea value={draft.body_md} onChange={(e) => setDraft({ ...draft, body_md: e.target.value })} rows={22} className="font-serif text-[1.0625rem]" />
                </Field>
                <Field label="Summary">
                  <Textarea value={draft.summary} onChange={(e) => setDraft({ ...draft, summary: e.target.value })} rows={3} placeholder="2–3 sentences" />
                </Field>
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label="Key points" hint="One per line">
                    <Textarea value={draft.key_points} onChange={(e) => setDraft({ ...draft, key_points: e.target.value })} rows={5} />
                  </Field>
                  <Field label="Tags" hint="Comma-separated">
                    <Input value={draft.tags} onChange={(e) => setDraft({ ...draft, tags: e.target.value })} placeholder="congress, budget" />
                  </Field>
                </div>
              </div>
            ) : (
              <>
                <h1 className="display mt-3 text-3xl font-bold leading-[1.05] sm:text-[2.6rem]">{article.headline}</h1>
                {article.dek && <p className="mt-4 font-serif text-xl italic leading-snug text-muted">{article.dek}</p>}
                <div className="prose dark:prose-invert mt-8 max-w-none font-serif text-[1.125rem] leading-[1.75] prose-p:text-ink/90 prose-headings:font-display prose-headings:tracking-tight prose-a:text-accent prose-strong:text-ink prose-blockquote:border-accent/60">
                  <Markdown>{article.body_md}</Markdown>
                </div>
                <p className="mt-8 border-t border-line-soft pt-4 text-sm text-faint">
                  {article.sources.length > 0 && article.sources.every(isCard)
                    ? 'Based on Funding and Pitch competition cards checked by the newsroom.'
                    : article.sources.length > 0 && article.sources.every(isSubmitted)
                    ? 'Based on a transcript submitted to the newsroom.'
                    : `Based on reporting from ${[...new Set(article.sources.map((s) => s.source.name))].join(', ')}.`}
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
                        {c.source_ids.length === 0 && (
                          <Tip tip={{ title: 'No source cited', description: 'This claim is not linked to any extracted source.' }}>
                            <span className="size-2.5 rounded-full border border-danger" />
                          </Tip>
                        )}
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
          <Decision article={article} pending={review.isPending} deleting={remove.isPending} lockedReason={editing ? 'Save or cancel your text edits first.' : undefined} onReview={decide} onDelete={async () => {
            const ok = await confirm({
              tone: 'danger',
              title: 'Delete this draft?',
              body: <p>The story stays in Stories, so you can write a fresh draft from it later. Your edits and notes on this draft are lost.</p>,
              confirmLabel: 'Delete draft',
            })
            if (ok) remove.mutate()
          }} />
          <Regenerate article={article} onDone={refresh} editing={editing} onReopen={() => decide('reopen')} />
          <AiTools
            article={article}
            editing={editing}
            onUseHeadline={(h) => save.mutate({ headline: h.headline, ...(h.dek ? { dek: h.dek } : {}) })}
            onUseBody={(body_md) => saveText.mutate({ body_md })}
          />
          <SocialPackCard articleId={article.id} headline={article.headline} />
          <Checks article={article} inks={inks} onRecheck={() => recheck.mutate()} rechecking={recheck.isPending} />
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
          <ImagePicker article={article} onPick={(c) => save.mutate({ image_url: c.url, image_credit: c.credit })} onUpdated={refresh} />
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
    <Tip tip={{ title: 'Change topic', description: 'Reassign this story to a different news category.' }}>
      <label className="relative inline-flex cursor-pointer items-center gap-1.5 rounded-md px-1.5 py-1 font-mono text-[0.6875rem] uppercase tracking-[0.14em] text-accent hover:bg-accent/10">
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
    </Tip>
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
          <span className="text-[0.8125rem] font-semibold" style={{ color: ink }}>{source.source.name}</span>
          <span className="ml-auto font-mono text-[0.625rem] text-faint">{ago(source.published_at ?? source.fetched_at)}</span>
        </div>
        {isSubmitted(source) ? (
          <p className="mt-2 text-sm leading-snug">{source.title}</p>
        ) : (
          <a href={source.url} target="_blank" rel="noreferrer" className="group mt-2 block text-sm leading-snug hover:text-accent">
            {source.title}
            <ExternalLink className="ml-1 inline size-3 opacity-50 group-hover:opacity-100" />
          </a>
        )}
        <div className="mt-2 flex items-center justify-between font-mono text-[0.625rem] text-faint">
          <span>
            {isCard(source)
              ? source.author ? `card · ${source.author}` : 'Funding / Pitch card'
              : isSubmitted(source) ? (source.author ? `transcript · ${source.author}` : 'submitted transcript') : host(source.url)}
          </span>
          {overlap && (
            <span className={clsx(overlap.overlap > threshold ? 'text-danger' : overlap.overlap > threshold / 2 ? 'text-accent' : 'text-success')}>
              {pct(overlap.overlap)} wording overlap
            </span>
          )}
        </div>
      </div>
      <Tip
        tip={{
          title: open ? 'Hide fact sheet' : 'Inspect fact sheet',
          description: `View ${facts.length} extracted facts, quotes, and wording overlap for ${source.source.name}.`,
        }}
      >
        <button
          onClick={() => setOpen(!open)}
          className="flex w-full items-center justify-between border-t border-line-soft px-4 py-2 text-xs text-muted hover:text-ink"
        >
          Fact sheet · {facts.length} facts
          <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
        </button>
      </Tip>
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
              {overlap.copied_runs.map((r, i) => <p key={i} className="mt-1 rounded bg-danger/10 px-2 py-1 font-mono text-[0.625rem] text-danger">…{r}…</p>)}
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

function Decision({
  article,
  pending,
  deleting,
  lockedReason,
  onReview,
  onDelete,
}: {
  article: ArticleDetail
  pending: boolean
  deleting: boolean
  /** Set while something (e.g. unsaved text edits) must be finished before deciding. */
  lockedReason?: string
  onReview: (a: ReviewAction) => void
  onDelete: () => void
}) {
  const risks = reviewRisks(article)
  const locked = Boolean(lockedReason)
  return (
    <Card className="p-5">
      <Eyebrow>Decision</Eyebrow>
      {article.status === 'draft' && (
        <div className="mt-3 grid grid-cols-2 gap-2">
          <Button
            variant="success"
            loading={pending}
            disabled={locked}
            tip={{ title: 'Approve draft', description: 'Mark this story as editor-approved and ready to publish.' }}
            disabledReason={lockedReason}
            icon={<Check className="size-4" />}
            onClick={() => onReview('approve')}
          >
            Approve
          </Button>
          <Button
            variant="danger"
            disabled={pending || locked}
            tip={{ title: 'Reject draft', description: 'Move this story to Rejected so it stays out of the publish queue.' }}
            disabledReason={lockedReason}
            icon={<X className="size-4" />}
            onClick={() => onReview('reject')}
          >
            Reject
          </Button>
        </div>
      )}
      {article.status === 'approved' && (
        <div className="mt-3 space-y-2">
          <Button
            variant="primary"
            className="w-full"
            loading={pending}
            disabled={locked}
            tip={{ title: 'Mark as published', description: 'Record that this story has gone live.' }}
            disabledReason={lockedReason}
            onClick={() => onReview('publish')}
          >
            Mark as published
          </Button>
          <Button
            variant="ghost"
            className="w-full"
            size="sm"
            disabled={pending || locked}
            tip={{ title: 'Move back to review', description: 'Return to Draft status so you can edit or rewrite with AI.' }}
            disabledReason={lockedReason}
            onClick={() => onReview('reopen')}
          >
            Move back to review
          </Button>
        </div>
      )}
      {(article.status === 'rejected' || article.status === 'published') && (
        <div className="mt-3">
          <Button
            variant="outline"
            className="w-full"
            loading={pending}
            disabled={locked}
            tip={{ title: 'Move back to review', description: 'Reopen this story in the Review queue.' }}
            disabledReason={lockedReason}
            onClick={() => onReview('reopen')}
          >
            Move back to review
          </Button>
        </div>
      )}
      {lockedReason ? (
        <p className="mt-2 text-xs text-faint">{lockedReason}</p>
      ) : (
        risks.length > 0 && (article.status === 'draft' || article.status === 'approved') && (
          <p className="mt-2 flex items-start gap-1.5 text-xs text-accent">
            <ShieldAlert className="mt-px size-3.5 shrink-0" />
            {risks.length === 1 ? '1 open warning' : `${risks.length} open warnings`} in Checks. You will be asked to confirm.
          </p>
        )
      )}
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line-soft pt-3">
        <div className="flex flex-wrap gap-1">
          <ExportButton id={article.id} format="md" />
          <ExportButton id={article.id} format="json" />
          <PdfButton article={article} />
        </div>
        <Tip disabled={deleting} tip={{ title: 'Delete draft', description: 'Delete this draft permanently. The underlying story cluster stays in Stories.', disabledReason: 'Deleting draft…' }}>
          <button onClick={onDelete} disabled={deleting} className="whitespace-nowrap text-xs text-faint hover:text-danger disabled:opacity-50">{deleting ? 'Deleting…' : 'Delete'}</button>
        </Tip>
      </div>
    </Card>
  )
}

/** The draft as a printable PDF (headline, photo, text, sources; the footer says whether it was approved). */
function PdfButton({ article }: { article: ArticleDetail }) {
  const [busy, setBusy] = useState(false)
  return (
    <Button
      size="sm"
      variant="ghost"
      loading={busy}
      icon={<FileText className="size-3.5" />}
      tip={{ title: 'Export PDF', description: 'Download this article as a PDF. Saved edits are included; unsaved edits are not.' }}
      onClick={async () => {
        setBusy(true)
        try {
          const blob = await api.exportArticlePdf(article.id)
          const url = URL.createObjectURL(blob)
          const a = Object.assign(document.createElement('a'), { href: url, download: `${article.slug || 'article'}-${article.id}.pdf` })
          a.click()
          setTimeout(() => URL.revokeObjectURL(url), 1000)
          toast.success('PDF downloaded')
        } catch (e) {
          toast.error("The PDF wasn't created", { description: (e as Error).message })
        } finally {
          setBusy(false)
        }
      }}
    >
      PDF
    </Button>
  )
}

function ExportButton({ id, format }: { id: number; format: 'md' | 'json' }) {
  return (
    <Button
      size="sm"
      variant="ghost"
      icon={format === 'md' ? <Copy className="size-3.5" /> : <FileDown className="size-3.5" />}
      tip={
        format === 'md'
          ? { title: 'Copy Markdown', description: 'Copy the formatted headline and article body to your clipboard.' }
          : { title: 'Download JSON', description: 'Export the full structured article payload and metadata as JSON.' }
      }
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

function Regenerate({
  article,
  onDone,
  editing,
  onReopen,
}: {
  article: ArticleDetail
  onDone: (d: ArticleDetail) => void
  editing: boolean
  onReopen: () => void
}) {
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
  const signedOff = article.status === 'approved' || article.status === 'published'
  return (
    <Card className="p-5">
      <Eyebrow>Rewrite with AI</Eyebrow>
      {signedOff ? (
        <div className="mt-3 space-y-3">
          <p className="text-sm text-muted">
            This article is {article.status}. Rewriting replaces its text, so move it back to review first.
          </p>
          <Button
            variant="outline"
            size="sm"
            className="w-full"
            tip={{ title: 'Move back to review', description: 'Return to Draft status so AI rewriting is unlocked.' }}
            onClick={onReopen}
          >
            Move back to review
          </Button>
        </div>
      ) : (
        <div className="mt-3 space-y-2">
          <Select
            value={tone}
            onChange={(e) => setTone(e.target.value)}
            aria-label="Style"
            disabled={regen.isPending}
            tip={{ title: 'Writing style', description: 'Choose the format and length for the rewritten draft.' }}
          >
            <option value="neutral">Neutral news story</option>
            <option value="explanatory">Explainer (why it matters)</option>
            <option value="brief">Brief (250–350 words)</option>
            <option value="detailed">Detailed (600–800 words)</option>
          </Select>
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note to the writer (optional)" maxLength={500} disabled={regen.isPending} />
          <Button
            className="w-full"
            loading={regen.isPending}
            disabled={editing}
            tip={{ title: 'Rewrite draft with AI', description: 'Regenerate the full story in the selected style and re-run all checks.', effect: 'ai' }}
            disabledReason={editing ? 'Save or cancel your text edits first.' : undefined}
            icon={<RefreshCw className="size-4" />}
            onClick={() => regen.mutate()}
          >
            {regen.isPending ? 'Rewriting… (up to a minute)' : 'Rewrite draft'}
          </Button>
          <p className="text-xs text-faint">
            {editing ? 'Save or cancel your text edits first.' : 'Replaces the current text and re-runs every check. Manual edits are not kept.'}
          </p>
        </div>
      )}
    </Card>
  )
}

const POLISH: { action: PolishAction; label: string; hint: string }[] = [
  { action: 'shorter', label: 'Shorter', hint: 'Cut to about two thirds, dropping the least important details' },
  { action: 'longer', label: 'Longer', hint: 'Add context already implied by the facts. No new facts.' },
  { action: 'simpler', label: 'Simpler', hint: 'Plain words and short sentences for a general reader' },
  { action: 'formal', label: 'More formal', hint: 'Measured, wire-service tone' },
  { action: 'tighten', label: 'Tighten', hint: 'Remove repetition and fix grammar and AP style, same length' },
]

const words = (text: string) => text.split(/\s+/).filter(Boolean).length

/** Headline ideas and quick edits. Every suggestion is previewed; nothing changes until the editor accepts it. */
function AiTools({
  article,
  editing,
  onUseHeadline,
  onUseBody,
}: {
  article: ArticleDetail
  editing: boolean
  onUseHeadline: (h: HeadlineIdea) => void
  onUseBody: (body_md: string) => void
}) {
  const confirm = useConfirm()
  const [ideas, setIdeas] = useState<HeadlineIdea[] | null>(null)
  const headlines = useMutation({
    mutationFn: () => api.headlineIdeas(article.id),
    onSuccess: (r) => setIdeas(r.options),
    onError: (e: Error) => toast.error('No headline ideas this time', { description: e.message }),
  })
  const polish = useMutation({
    mutationFn: (action: PolishAction) => api.polish(article.id, action),
    onSuccess: async (r, action) => {
      const label = POLISH.find((p) => p.action === action)!.label
      const ok = await confirm({
        title: `Use the "${label}" version?`,
        body: (
          <div className="space-y-2">
            {r.summary_of_changes && <p>{r.summary_of_changes}</p>}
            <p className="font-mono text-[0.6875rem] text-faint">{words(article.body_md)} → {words(r.body_md)} words</p>
            <div className="prose prose-sm max-h-72 max-w-none overflow-y-auto rounded-lg border border-line-soft bg-panel-2/40 p-3 text-ink dark:prose-invert">
              <Markdown>{r.body_md}</Markdown>
            </div>
            <p>Using it replaces the story text. The wording check re-runs; run the fact check again before approving.</p>
          </div>
        ),
        confirmLabel: 'Use this text',
        cancelLabel: 'Keep mine',
      })
      if (ok) onUseBody(r.body_md)
    },
    onError: (e: Error) => toast.error("The edit didn't work", { description: e.message }),
  })
  const signedOff = article.status === 'approved' || article.status === 'published'
  const locked = editing
    ? 'Save or cancel your text edits first.'
    : signedOff
      ? `This article is ${article.status}. Move it back to review to change it.`
      : null

  return (
    <Card className="p-5">
      <Eyebrow className="flex items-center gap-1.5"><Sparkles className="size-3.5" /> AI editing tools</Eyebrow>
      <div className="mt-3 space-y-4">
        <div>
          <Button
            size="sm"
            className="w-full"
            loading={headlines.isPending}
            disabled={!!locked}
            tip={{
              title: ideas ? 'More headline ideas' : 'Suggest headlines',
              description: 'Generate five alternative headline and dek options from this story.',
              effect: 'ai',
            }}
            disabledReason={locked ?? undefined}
            onClick={() => headlines.mutate()}
          >
            {ideas ? 'More headline ideas' : 'Suggest headlines'}
          </Button>
          {ideas && (
            <ul className="mt-2 divide-y divide-line-soft rounded-lg border border-line-soft">
              {ideas.map((h) => (
                <li key={h.headline}>
                  <Tip disabled={!!locked} block tip={{ title: 'Use this headline', description: 'Apply this suggested headline and dek to the draft.', disabledReason: locked ?? undefined }}>
                    <button
                      onClick={() => {
                        onUseHeadline(h)
                        setIdeas(null)
                      }}
                      disabled={!!locked}
                      className="w-full px-3 py-2 text-left transition-colors hover:bg-panel-2 disabled:opacity-50"
                    >
                      {h.angle && <span className="font-mono text-[0.625rem] uppercase tracking-wider text-faint">{h.angle}</span>}
                      <span className="block text-sm font-medium leading-snug">{h.headline}</span>
                      {h.dek && <span className="mt-0.5 block text-xs text-muted">{h.dek}</span>}
                    </button>
                  </Tip>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <p className="mb-2 text-xs text-muted">Quick edits. You see the result before anything changes.</p>
          <div className="flex flex-wrap gap-1.5">
            {POLISH.map((p) => (
              <Button
                key={p.action}
                size="sm"
                variant="outline"
                loading={polish.isPending && polish.variables === p.action}
                disabled={!!locked || polish.isPending}
                tip={{ title: p.label, description: p.hint, effect: 'ai' }}
                disabledReason={locked ?? (polish.isPending ? 'Another quick edit is currently running.' : undefined)}
                onClick={() => polish.mutate(p.action)}
              >
                {p.label}
              </Button>
            ))}
          </div>
          {locked && <p className="mt-2 text-xs text-faint">{locked}</p>}
        </div>
      </div>
    </Card>
  )
}

function Checks({
  article,
  inks,
  onRecheck,
  rechecking,
}: {
  article: ArticleDetail
  inks: Map<number, string>
  onRecheck: () => void
  rechecking: boolean
}) {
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
      <div className="flex items-center justify-between">
        <Eyebrow>Checks</Eyebrow>
        <Button
          size="sm"
          variant="ghost"
          loading={rechecking}
          icon={<RefreshCw className="size-3.5" />}
          onClick={onRecheck}
          tip={{ title: 'Re-run checks', description: 'Re-run wording originality and AI fact checks against the current saved text.', effect: 'ai' }}
        >
          {rechecking ? 'Checking…' : 'Re-run'}
        </Button>
      </div>
      {fc?.stale && (
        <div className="mt-3 rounded-lg border border-accent/30 bg-accent/10 p-3 text-xs leading-relaxed">
          <p className="font-medium text-ink">Text changed since the fact check</p>
          <p className="mt-0.5 text-muted">The result below describes the earlier text. Re-run the checks before approving.</p>
          <Button
            size="sm"
            variant="primary"
            className="mt-2"
            loading={rechecking}
            tip={{ title: 'Re-run checks now', description: 'Update the fact check and originality score for your edited draft.', effect: 'ai' }}
            onClick={onRecheck}
          >
            Re-run checks now
          </Button>
        </div>
      )}
      <div className="mt-3 space-y-4">
        <div>
          <div className="flex items-center justify-between">
            <span className="text-sm">Original wording</span>
            <OriginalityMeter score={article.originality_score} />
          </div>
          <p className="mt-1 text-xs text-faint">
            {od?.flagged ? 'Too close to a source. Rewrite before approving.' : 'No long passages copied from any source.'}
            {od?.rewritten && ' Auto-rewritten once by the originality check.'}
            {od?.edited && ' Re-scored after your edit.'}
            {od?.rewrite_failed && ' The automatic rewrite could not run (AI unavailable), so use Rewrite with AI.'}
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

function ImagePicker({ article, onPick, onUpdated }: { article: ArticleDetail; onPick: (c: ImageCandidate) => void; onUpdated: (d: ArticleDetail) => void }) {
  const candidates = article.image_candidates ?? []
  const confirm = useConfirm()
  const [query, setQuery] = useState('')
  const search = useMutation({
    mutationFn: (q: string) => api.searchImages(article.id, q),
    onSuccess: (d) => {
      const added = (d.image_candidates?.length ?? 0) - candidates.length
      onUpdated(d)
      toast.success(added > 0 ? `Found ${added} more image${added === 1 ? '' : 's'}` : 'No new images', {
        description: added > 0 ? 'They are at the start of the list.' : 'Everything found was already in the list. Try other words.',
      })
    },
    onError: (e: Error) => toast.error('Image search failed', { description: e.message }),
  })
  const q = query.trim()
  return (
    <Card className="p-5">
      <Eyebrow>Image</Eyebrow>
      <form
        className="mt-3 flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (q.length >= 2) search.mutate(q)
        }}
      >
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search free images, e.g. Baltimore harbor"
          aria-label="Search free images"
          maxLength={100}
          className="h-9"
        />
        <Button
          type="submit"
          size="sm"
          className="h-9"
          loading={search.isPending}
          disabled={q.length < 2}
          tip={{ title: 'Search free photos', description: 'Search Pexels, Unsplash, and Wikimedia Commons for article photos.', effect: 'ai' }}
          disabledReason={q.length < 2 ? 'Type at least 2 characters.' : undefined}
          icon={<Search className="size-4" />}
        >
          <span className="sr-only">Search</span>
        </Button>
      </form>
      {candidates.length === 0 ? (
        <p className="mt-2 text-sm text-muted">No images yet. Search above with a place, object or setting from the story.</p>
      ) : (
        <>
          <div className="mt-3 grid grid-cols-3 gap-2">
            {candidates.map((c) => {
              const active = c.url === article.image_url
              return (
                <Tip
                  key={c.url}
                  tip={{
                    title: c.credit || 'Candidate photo',
                    description: [c.license, !c.safe ? 'Reference only — check rights before publishing.' : 'Free-licensed image. Click to select.'].filter(Boolean).join(' · '),
                  }}
                >
                  <button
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
                    {!c.safe && <span className="absolute inset-x-0 bottom-0 bg-canvas/85 py-0.5 text-center font-mono text-[0.5625rem] uppercase text-danger">reference</span>}
                    {active && <span className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent"><Check className="size-3" /></span>}
                  </button>
                </Tip>
              )
            })}
          </div>
          <p className="mt-2 text-[0.6875rem] text-faint">Free-licensed images first. Faded ones are the outlets' own photos, shown for reference only.</p>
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
            const label = r === 1 ? 'Good draft' : 'Poor draft'
            return (
              <Tip
                key={r}
                tip={{
                  title: label,
                  description: r === 1 ? 'Rate this draft favorably for prompt feedback.' : 'Flag this draft as needing prompt improvement.',
                }}
              >
                <button
                  aria-label={label}
                  onClick={() => onSave({ rating: article.rating === r ? 0 : r })}
                  className={clsx('grid size-8 place-items-center rounded-lg transition-colors', article.rating === r ? (r === 1 ? 'bg-success/15 text-success' : 'bg-danger/15 text-danger') : 'text-faint hover:bg-panel-2 hover:text-ink')}
                >
                  <Icon className="size-4" />
                </button>
              </Tip>
            )
          })}
        </div>
      </div>
      <Textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} placeholder="Notes for the team or for tuning prompts" className="mt-3 text-[0.8125rem]" />
      {notes !== (article.reviewer_notes ?? '') && (
        <Button
          size="sm"
          className="mt-2"
          tip={{ title: 'Save note', description: 'Store this reviewer note with the draft.' }}
          onClick={() => onSave({ reviewer_notes: notes })}
        >
          Save note
        </Button>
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
