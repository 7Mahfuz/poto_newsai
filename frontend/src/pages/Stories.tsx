import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowUpRight, EyeOff, Layers, PenLine } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Card, Empty, Eyebrow, PageHeader, Select, Skeleton } from '../components/ui'
import { api } from '../lib/api'
import { ago } from '../lib/format'
import { inkForName } from '../lib/ink'
import type { Cluster } from '../lib/types'

const STATUS_LABEL: Record<string, string> = {
  collecting: 'Gathering coverage',
  ready: 'Ready to write',
  generated: 'Draft written',
  ignored: 'Ignored',
  failed: 'Writing failed',
}

export function Stories() {
  const [hours, setHours] = useState(48)
  const [minOutlets, setMinOutlets] = useState(1)
  const q = useQuery({ queryKey: ['stories', hours, minOutlets], queryFn: () => api.stories({ hours, min_outlets: minOutlets }) })

  return (
    <div>
      <PageHeader eyebrow="Stories" title="Who's covering what">
        Articles about the same event are grouped into one story. Stories covered by more outlets give the AI more facts to cross-check.
      </PageHeader>
      <div className="mb-6 flex flex-wrap gap-3">
        <div className="w-44">
          <Select value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Time window">
            <option value={24}>Last 24 hours</option>
            <option value={48}>Last 48 hours</option>
            <option value={168}>Last 7 days</option>
          </Select>
        </div>
        <div className="w-52">
          <Select value={minOutlets} onChange={(e) => setMinOutlets(Number(e.target.value))} aria-label="Minimum outlets">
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
          Stories appear after the pipeline pulls articles from your sources. Try a longer time window or add more sources.
        </Empty>
      ) : (
        <div className="space-y-3">{q.data.map((c) => <StoryRow key={c.id} c={c} />)}</div>
      )}
    </div>
  )
}

const MAX_AUTO_TRIES = 3 // backend MAX_GENERATION_ATTEMPTS

/** Turn provider error dumps into one readable line (the full text stays in the tooltip). */
function friendlyError(raw: string) {
  if (/rate.?limit|429|quota/i.test(raw)) return 'the AI providers were rate-limited.'
  if (/not configured|No AI keys/i.test(raw)) return 'no AI provider is configured.'
  if (/no body|no extracted source text/i.test(raw)) return 'the AI returned an empty article.'
  const first = raw.replace(/^\w+Error:\s*/, '').split(' | ')[0]
  return first.length > 160 ? `${first.slice(0, 160)}…` : first
}

function StoryRow({ c }: { c: Cluster }) {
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
      toast.error("Draft wasn't written", { description: friendlyError(e.message) })
      qc.invalidateQueries({ queryKey: ['stories'] }) // shows the reason on the story row
    },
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

  return (
    <Card className={clsx('transition-colors', c.status === 'ignored' && 'opacity-50')}>
      <div className="flex flex-wrap items-start gap-4 p-5">
        <div className="flex w-14 shrink-0 flex-col items-center">
          <span className={clsx('display text-3xl font-bold', multi ? 'text-accent' : 'text-faint')}>{c.outlets.length}</span>
          <span className="font-mono text-[10px] uppercase tracking-wider text-faint">{c.outlets.length === 1 ? 'outlet' : 'outlets'}</span>
        </div>
        <div className="min-w-0 flex-1">
          <button onClick={() => setOpen(!open)} className="text-left">
            <h3 className="display text-lg font-semibold leading-snug hover:text-accent">{c.title}</h3>
          </button>
          <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted">
            {c.outlets.map((o) => (
              <span key={o} className="flex items-center gap-1.5"><span className="size-2 rounded-full" style={{ background: inkForName(o) }} />{o}</span>
            ))}
            <span className="font-mono text-faint">· {c.article_count} articles · first seen {ago(c.first_seen)}</span>
          </div>
          {c.status === 'failed' && c.last_error && (
            <p className="mt-2 rounded-lg bg-danger/8 px-3 py-2 text-xs leading-relaxed text-danger" title={c.last_error}>
              <span className="font-medium">Couldn't write a draft</span>
              {c.generation_attempts > 0 && ` (automatic try ${Math.min(c.generation_attempts, MAX_AUTO_TRIES)} of ${MAX_AUTO_TRIES})`}: {friendlyError(c.last_error)}
              {c.generation_attempts >= MAX_AUTO_TRIES && ' The pipeline has stopped retrying; use Write draft to try again.'}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Eyebrow className={clsx(c.status === 'ready' && 'text-success', c.status === 'failed' && 'text-danger')}>{statusLabel}</Eyebrow>
          {c.generated_id ? (
            <Link to={`/review/${c.generated_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-line px-3 text-[13px] hover:border-faint">
              Open draft <ArrowUpRight className="size-3.5" />
            </Link>
          ) : (
            c.status !== 'ignored' && (
              <Button size="sm" variant="outline" loading={generate.isPending} icon={<PenLine className="size-3.5" />} onClick={() => generate.mutate()}>
                Write draft
              </Button>
            )
          )}
          {!c.generated_id && (
            <Button size="sm" variant="ghost" aria-label={c.status === 'ignored' ? 'Restore story' : 'Ignore story'} onClick={() => ignore.mutate()} icon={<EyeOff className="size-3.5" />} />
          )}
        </div>
      </div>
      {open && (
        <ul className="divide-y divide-line-soft border-t border-line-soft">
          {c.articles.map((a) => (
            <li key={a.id} className="flex items-center gap-3 px-5 py-2.5 text-sm">
              <span className="size-2 shrink-0 rounded-full" style={{ background: inkForName(a.source.name) }} />
              <span className="w-32 shrink-0 truncate text-xs text-muted">{a.source.name}</span>
              <a href={a.url} target="_blank" rel="noreferrer" className="min-w-0 flex-1 truncate hover:text-accent">{a.title}</a>
              <span className="shrink-0 font-mono text-[10px] text-faint">{ago(a.published_at ?? a.fetched_at)}</span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
