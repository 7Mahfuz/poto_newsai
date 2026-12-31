import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowUpRight, ChevronDown, EyeOff, Layers, PenLine, RefreshCcw, Sparkles, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, Eyebrow, Field, PageHeader, Select, Skeleton, Textarea } from '../components/ui'
import { FreeSourcesPaused } from '../components/FreeSources'
import { api } from '../lib/api'
import { ago, friendlyAiError } from '../lib/format'
import { inkForName } from '../lib/ink'
import type { Cluster, RawArticle, Tone } from '../lib/types'

const STATUS_LABEL: Record<string, string> = {
  collecting: 'Gathering coverage',
  ready: 'Ready to write',
  generated: 'Draft written',
  ignored: 'Ignored',
  failed: 'Writing failed',
}

/** Backend MAX_COMPOSE_SOURCES: the most articles one combined draft can be built from. */
const MAX_PICK = 8

type Picked = { article: RawArticle; storyId: number }
type Selection = {
  picked: Map<number, Picked>
  toggle: (article: RawArticle, storyId: number) => void
  setMany: (articles: RawArticle[], storyId: number, on: boolean) => void
}

export function Stories() {
  const [hours, setHours] = useState(48)
  const [minOutlets, setMinOutlets] = useState(1)
  const [composing, setComposing] = useState(false)
  // Kept outside the query data, so ticks survive changing the filters or a refetch.
  const [picked, setPicked] = useState<Map<number, Picked>>(new Map())
  const q = useQuery({ queryKey: ['stories', hours, minOutlets], queryFn: () => api.stories({ hours, min_outlets: minOutlets }) })

  const toggle = useCallback((article: RawArticle, storyId: number) => {
    setPicked((prev) => {
      const next = new Map(prev)
      if (next.has(article.id)) next.delete(article.id)
      else if (next.size < MAX_PICK) next.set(article.id, { article, storyId })
      return next
    })
  }, [])
  const setMany = useCallback((articles: RawArticle[], storyId: number, on: boolean) => {
    setPicked((prev) => {
      const next = new Map(prev)
      for (const a of articles) {
        if (!on) next.delete(a.id)
        else if (a.has_text && !next.has(a.id) && next.size < MAX_PICK) next.set(a.id, { article: a, storyId })
      }
      return next
    })
  }, [])
  const selection: Selection = { picked, toggle, setMany }
  const clear = () => setPicked(new Map())

  return (
    <div className={clsx(picked.size > 0 && 'pb-24')}>
      <PageHeader eyebrow="Stories" title="Who's covering what">
        Articles about the same event are grouped into one story. Open a story and tick articles (from one story or
        several) to have the AI build a new article from just those.
      </PageHeader>
      <FreeSourcesPaused />
      <div className="mb-6 flex flex-wrap gap-3">
        <div className="w-44">
          <Select
            value={hours}
            onChange={(e) => setHours(Number(e.target.value))}
            aria-label="Time window"
            tip={{ title: 'Time window', description: 'Show story clusters collected within this lookback period.' }}
          >
            <option value={24}>Last 24 hours</option>
            <option value={48}>Last 48 hours</option>
            <option value={168}>Last 7 days</option>
          </Select>
        </div>
        <div className="w-52">
          <Select
            value={minOutlets}
            onChange={(e) => setMinOutlets(Number(e.target.value))}
            aria-label="Minimum outlets"
            tip={{ title: 'Outlet threshold', description: 'Filter to stories confirmed by at least this many distinct outlets.' }}
          >
            <option value={1}>All stories</option>
            <option value={2}>Covered by 2+ outlets</option>
            <option value={3}>Covered by 3+ outlets</option>
          </Select>
        </div>
      </div>
      {q.isLoading ? (
        <div className="space-y-3">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-28" />)}</div>
      ) : !q.data?.length ? (
        <Empty icon={<Layers className="size-6" />} title="No stories in this window">
          Stories appear after NewsAI collects articles from the sources you follow (every hour, or press Collect new articles now). Try a longer time window or add more sources.
        </Empty>
      ) : (
        <div className="space-y-3">{q.data.map((c) => <StoryRow key={c.id} c={c} selection={selection} />)}</div>
      )}

      {picked.size > 0 && <SelectionBar picked={picked} onClear={clear} onCompose={() => setComposing(true)} />}
      {composing && (
        <ComposeDialog
          picked={picked}
          onRemove={(a) => toggle(a, picked.get(a.id)?.storyId ?? 0)}
          onClose={() => setComposing(false)}
          onDone={() => {
            setComposing(false)
            clear()
          }}
        />
      )}
    </div>
  )
}

const MAX_AUTO_TRIES = 3 // backend MAX_GENERATION_ATTEMPTS

function StoryRow({ c, selection }: { c: Cluster; selection: Selection }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const generate = useMutation({
    mutationFn: () => api.generateStory(c.id),
    onSuccess: (a) => {
      toast.success('Draft written', { description: a.headline })
      qc.invalidateQueries({ queryKey: ['stories'] })
      navigate(`/review/${a.id}`)
    },
    onError: (e: Error) => {
      toast.error("Draft wasn't written", { description: friendlyAiError(e.message) })
      qc.invalidateQueries({ queryKey: ['stories'] }) // shows the reason on the story row
    },
  })
  const update = useMutation({
    mutationFn: () => api.writeStoryUpdate(c.id),
    onSuccess: (a) => {
      toast.success('Update draft written', { description: a.headline })
      qc.invalidateQueries({ queryKey: ['stories'] })
      navigate(`/review/${a.id}`)
    },
    onError: (e: Error) => toast.error("The update wasn't written", { description: friendlyAiError(e.message) }),
  })
  const ignore = useMutation({
    mutationFn: () => api.ignoreStory(c.id),
    onSuccess: (updated) => {
      qc.invalidateQueries({ queryKey: ['stories'] })
      if (updated.status === 'ignored')
        toast('Story ignored', {
          description: c.title,
          action: { label: 'Undo', onClick: () => api.ignoreStory(c.id).then(() => qc.invalidateQueries({ queryKey: ['stories'] })) },
        })
      else toast.success('Story restored', { description: c.title })
    },
    onError: (e: Error) => toast.error("Story wasn't updated", { description: e.message }),
  })
  const multi = c.outlets.length >= 2
  // A deleted draft leaves the story marked "generated" so the pipeline won't silently rewrite it.
  const draftDeleted = c.status === 'generated' && !c.generated_id
  const statusLabel = draftDeleted ? 'Draft deleted' : STATUS_LABEL[c.status] ?? c.status

  const { picked, toggle, setMany } = selection
  const usable = c.articles.filter((a) => a.has_text)
  const pickedHere = c.articles.filter((a) => picked.has(a.id)).length
  const allPicked = usable.length > 0 && usable.every((a) => picked.has(a.id))
  const full = picked.size >= MAX_PICK

  return (
    <Card className={clsx('transition-colors', c.status === 'ignored' && 'opacity-50', pickedHere > 0 && 'border-accent/50')}>
      <div className="flex flex-wrap items-start gap-4 p-5">
        <div className="flex w-14 shrink-0 flex-col items-center">
          <span className={clsx('display text-3xl font-bold', multi ? 'text-accent' : 'text-faint')}>{c.outlets.length}</span>
          <span className="font-condensed text-[0.6875rem] uppercase tracking-wide text-faint">{c.outlets.length === 1 ? 'outlet' : 'outlets'}</span>
        </div>
        <div className="min-w-0 flex-1">
          <Tip
            tip={{
              title: open ? 'Hide articles' : 'Show articles',
              description: `Expand or collapse the ${c.article_count} source article${c.article_count === 1 ? '' : 's'} in this story cluster.`,
            }}
          >
            <button onClick={() => setOpen(!open)} className="text-left" aria-expanded={open}>
              <h3 className="display text-lg font-semibold leading-snug hover:text-accent">{c.title}</h3>
            </button>
          </Tip>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted">
            {c.outlets.map((o) => (
              <span key={o} className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: inkForName(o) }} />{o}</span>
            ))}
            <span className="font-condensed text-faint">· first seen {ago(c.first_seen)}</span>
          </div>
          <Tip
            tip={{
              title: open ? 'Hide articles' : 'Inspect grouped articles',
              description: 'Pick individual source articles from this cluster to combine into a custom story.',
            }}
          >
            <button
              onClick={() => setOpen(!open)}
              aria-expanded={open}
              className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-muted hover:text-accent"
            >
              <ChevronDown className={clsx('size-3.5 transition-transform', open && 'rotate-180')} />
              {open ? 'Hide articles' : `Show ${c.article_count} ${c.article_count === 1 ? 'article' : 'articles'} to pick from`}
              {pickedHere > 0 && <span className="ml-1 rounded-pill bg-accent/12 px-1.5 py-0.5 text-[0.625rem] text-accent">{pickedHere} picked</span>}
            </button>
          </Tip>
          {c.published_id && c.new_since_published > 0 && (
            <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-info/25 bg-info/8 px-3 py-2 text-xs">
              <RefreshCcw className="size-3.5 shrink-0 text-info" />
              <span className="flex-1 basis-56 text-ink">
                <span className="font-medium">
                  {c.new_since_published} new {c.new_since_published === 1 ? 'article' : 'articles'} since you published
                </span>
                <span className="text-muted"> {ago(c.published_at)}. Write an update instead of a separate story.</span>
              </span>
              {c.update_draft_id ? (
                <Tip tip={{ title: 'Open update draft', description: 'Review the updated draft prepared for this published story.' }}>
                  <Link to={`/review/${c.update_draft_id}`} className="inline-flex items-center gap-1 font-medium text-info hover:underline">
                    Open update draft <ArrowUpRight className="size-3.5" />
                  </Link>
                </Tip>
              ) : (
                <Button
                  size="sm"
                  variant="outline"
                  loading={update.isPending}
                  icon={<PenLine className="size-3.5" />}
                  onClick={() => update.mutate()}
                  tip={{
                    title: 'Write an update',
                    description: 'The AI rewrites the published story with the new facts. You review it like any draft; the published article is not changed.',
                    effect: 'ai',
                  }}
                >
                  {update.isPending ? 'Writing update… (up to a minute)' : 'Write an update'}
                </Button>
              )}
            </div>
          )}
          {c.status === 'failed' && c.last_error && (
            <Tip tip={{ title: 'Raw error message', description: c.last_error }}>
              <p className="mt-2 rounded-lg bg-danger/8 px-3 py-2 text-xs leading-relaxed text-danger">
                <span className="font-medium">Couldn't write a draft</span>
                {c.generation_attempts > 0 && ` (automatic try ${Math.min(c.generation_attempts, MAX_AUTO_TRIES)} of ${MAX_AUTO_TRIES})`}: {friendlyAiError(c.last_error)}
                {c.generation_attempts >= MAX_AUTO_TRIES && ' Automatic retries have stopped; use Write draft to try again.'}
              </p>
            </Tip>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Eyebrow className={clsx(c.status === 'ready' && 'text-success', c.status === 'failed' && 'text-danger')}>{statusLabel}</Eyebrow>
          {c.generated_id ? (
            <Tip tip={{ title: 'Open draft', description: 'Inspect and edit the generated draft in the Review desk.' }}>
              <Link to={`/review/${c.generated_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-3 font-condensed text-sm font-semibold hover:border-faint">
                Open draft <ArrowUpRight className="size-3.5" />
              </Link>
            </Tip>
          ) : (
            c.status !== 'ignored' && (
              <Button
                size="sm"
                variant="outline"
                loading={generate.isPending}
                icon={<PenLine className="size-3.5" />}
                tip={{ title: 'Write draft', description: 'Have the AI synthesize all articles in this cluster into an original story.', effect: 'ai' }}
                onClick={() => generate.mutate()}
              >
                Write draft
              </Button>
            )
          )}
          {!c.generated_id && (
            <Button
              size="sm"
              variant="ghost"
              aria-label={c.status === 'ignored' ? 'Restore story' : 'Ignore story'}
              tip={{
                title: c.status === 'ignored' ? 'Restore story' : 'Ignore story',
                description: c.status === 'ignored' ? 'Bring this story back into active consideration.' : 'Dim this cluster and prevent automatic draft generation.',
              }}
              onClick={() => ignore.mutate()}
              icon={<EyeOff className="size-3.5" />}
            />
          )}
        </div>
      </div>
      {open && (
        <div className="border-t border-line-soft">
          <div className="flex flex-wrap items-center justify-between gap-2 bg-panel-2/40 px-5 py-2 text-xs text-muted">
            <span>Tick the articles the AI should build a new article from.</span>
            {usable.length > 0 && (
              <Tip
                disabled={!allPicked && full}
                tip={{
                  title: allPicked ? 'Untick all in this story' : 'Tick all in this story',
                  description: allPicked ? 'Remove every article from this story from your selection.' : `Select all ${usable.length} readable articles in this cluster.`,
                  disabledReason: `You can combine up to ${MAX_PICK} articles.`,
                }}
              >
                <button
                  className="font-medium text-accent hover:underline disabled:cursor-not-allowed disabled:opacity-50 disabled:no-underline"
                  disabled={!allPicked && full}
                  onClick={() => setMany(usable, c.id, !allPicked)}
                >
                  {allPicked ? 'Untick all in this story' : 'Tick all in this story'}
                </button>
              </Tip>
            )}
          </div>
          <ul className="divide-y divide-line-soft">
            {c.articles.map((a) => {
              const checked = picked.has(a.id)
              const reason = !a.has_text
                ? "Full text not extracted yet, so the AI can't use it. It will be after the next automatic collection."
                : !checked && full
                  ? `You can combine up to ${MAX_PICK} articles. Untick one to pick this.`
                  : undefined
              return (
                <li key={a.id} className={clsx('flex items-center gap-3 px-5 py-2.5 text-sm', checked && 'bg-accent/5')}>
                  <Tip
                    disabled={!!reason}
                    tip={{
                      title: checked ? 'Remove from selection' : 'Pick for custom story',
                      description: `Include "${a.source.name}" in your combined article.`,
                      disabledReason: reason,
                    }}
                  >
                    <input
                      type="checkbox"
                      className="size-4 shrink-0 cursor-pointer accent-accent disabled:cursor-not-allowed"
                      checked={checked}
                      disabled={!!reason}
                      aria-label={`Use "${a.title}" from ${a.source.name}`}
                      onChange={() => toggle(a, c.id)}
                    />
                  </Tip>
                  <span className="size-2 shrink-0 rounded-full" style={{ background: inkForName(a.source.name) }} />
                  <span className="w-32 shrink-0 truncate text-xs text-muted">{a.source.name}</span>
                  <a href={a.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate hover:text-accent">{a.title}</a>
                  {!a.has_text && (
                    <Tip tip={{ title: 'Full text missing', description: reason }}>
                      <span className="shrink-0 font-condensed text-[0.6875rem] text-faint">no text yet</span>
                    </Tip>
                  )}
                  <span className="shrink-0 font-condensed text-[0.6875rem] text-faint">{ago(a.published_at ?? a.fetched_at)}</span>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </Card>
  )
}

function SelectionBar({ picked, onClear, onCompose }: { picked: Map<number, Picked>; onClear: () => void; onCompose: () => void }) {
  const items = [...picked.values()]
  const stories = new Set(items.map((p) => p.storyId)).size
  const outlets = new Set(items.map((p) => p.article.source.name)).size
  return (
    <div className="fixed inset-x-0 bottom-0 z-30 flex justify-center px-4 pb-4">
      <div className="flex w-full max-w-3xl flex-wrap items-center gap-3 rounded-2xl border border-line bg-panel px-4 py-3 shadow-2xl motion-safe:animate-dialog-in">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">
            {picked.size} {picked.size === 1 ? 'article' : 'articles'} picked
            <span className="font-normal text-muted"> · {outlets} {outlets === 1 ? 'outlet' : 'outlets'}, {stories} {stories === 1 ? 'story' : 'stories'}</span>
          </p>
          <p className="text-xs text-faint">
            {outlets < 2 ? 'Tip: pick articles from 2+ outlets so the AI can cross-check facts.' : `Up to ${MAX_PICK} articles.`}
          </p>
        </div>
        <Button size="sm" variant="ghost" tip={{ title: 'Clear selection', description: 'Untick all selected articles.' }} onClick={onClear}>Clear</Button>
        <Button
          size="sm"
          variant="primary"
          icon={<Sparkles className="size-3.5" />}
          tip={{ title: 'Build article with AI', description: 'Open the writer dialog to choose tone and instructions for these articles.', effect: 'ai' }}
          onClick={onCompose}
        >
          Build article with AI
        </Button>
      </div>
    </div>
  )
}

function ComposeDialog({
  picked,
  onRemove,
  onClose,
  onDone,
}: {
  picked: Map<number, Picked>
  onRemove: (a: RawArticle) => void
  onClose: () => void
  onDone: () => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const ref = useRef<HTMLDialogElement>(null)
  const [tone, setTone] = useState<Tone>('neutral')
  const [note, setNote] = useState('')
  const items = [...picked.values()]

  const compose = useMutation({
    mutationFn: () => api.composeStory({ raw_article_ids: items.map((p) => p.article.id), tone, note: note.trim() || undefined }),
    onSuccess: (a) => {
      toast.success('New article drafted', { description: a.headline })
      qc.invalidateQueries({ queryKey: ['stories'] })
      qc.invalidateQueries({ queryKey: ['articles'] })
      onDone()
      navigate(`/review/${a.id}`)
    },
    // The dialog stays open with the picks intact, so the editor can just try again.
    onError: (e: Error) => toast.error("The article wasn't written", { description: friendlyAiError(e.message) }),
  })

  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  useEffect(() => {
    if (picked.size === 0) onClose() // the editor removed every article from inside the dialog
  }, [picked.size, onClose])

  const close = () => {
    if (!compose.isPending) onClose()
  }

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
      aria-labelledby="compose-title"
      className="m-auto w-[min(36rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      <div className="p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="compose-title" className="display text-xl font-semibold leading-tight">Build a new article</h2>
            <p className="mt-1 text-sm text-muted">
              The AI pulls the facts out of these {items.length} {items.length === 1 ? 'article' : 'articles'} and writes an original
              draft from them. It goes to Review like any other draft, with the usual wording and fact checks.
            </p>
          </div>
          <Button
            size="sm"
            variant="ghost"
            aria-label="Close"
            onClick={close}
            disabled={compose.isPending}
            tip={{ title: 'Close dialog', description: 'Return to Stories without starting generation.', shortcut: 'Esc' }}
            disabledReason="Wait for writing to finish."
            icon={<X className="size-4" />}
          />
        </div>

        <ul className="mt-4 max-h-56 divide-y divide-line-soft overflow-y-auto rounded-xl border border-line-soft">
          {items.map(({ article: a }) => (
            <li key={a.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className="size-2 shrink-0 rounded-full" style={{ background: inkForName(a.source.name) }} />
              <span className="w-28 shrink-0 truncate text-xs text-muted">{a.source.name}</span>
              <Tip tip={{ title: a.title, description: a.source.name }}>
                <span className="min-w-0 flex-1 truncate">{a.title}</span>
              </Tip>
              <Tip
                disabled={compose.isPending}
                tip={{
                  title: 'Remove article',
                  description: `Exclude "${a.title}" from this story.`,
                  disabledReason: 'Writing is currently in progress.',
                }}
              >
                <button
                  className="shrink-0 rounded p-1 text-faint hover:bg-panel-2 hover:text-ink disabled:opacity-50"
                  aria-label={`Remove "${a.title}"`}
                  disabled={compose.isPending}
                  onClick={() => onRemove(a)}
                >
                  <X className="size-3.5" />
                </button>
              </Tip>
            </li>
          ))}
        </ul>

        <div className="mt-4 space-y-3">
          <Field label="Style">
            <Select
              value={tone}
              onChange={(e) => setTone(e.target.value as Tone)}
              disabled={compose.isPending}
              tip={{ title: 'Story style', description: 'Select the length and editorial tone for the AI writer.' }}
            >
              <option value="neutral">Neutral news story</option>
              <option value="explanatory">Explainer (why it matters)</option>
              <option value="brief">Brief (250–350 words)</option>
              <option value="detailed">Detailed (600–800 words)</option>
            </Select>
          </Field>
          <Field label="Note to the writer (optional)" hint="E.g. which angle to lead with, or what to compare across the articles.">
            <Textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              maxLength={500}
              placeholder="Lead with what this means for local schools"
              disabled={compose.isPending}
            />
          </Field>
        </div>

        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-end">
          <Button
            variant="ghost"
            onClick={close}
            disabled={compose.isPending}
            tip={{ title: 'Cancel', description: 'Close this dialog without writing a draft.' }}
          >
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={compose.isPending}
            icon={<Sparkles className="size-4" />}
            tip={{ title: 'Write article', description: 'Extract facts from the picked sources and draft an original story for Review.', effect: 'ai' }}
            onClick={() => compose.mutate()}
          >
            {compose.isPending ? 'Writing… (up to a minute)' : 'Write article'}
          </Button>
        </div>
      </div>
    </dialog>
  )
}
