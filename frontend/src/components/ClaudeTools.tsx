import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Globe, ScanText } from 'lucide-react'
import { Fragment } from 'react'
import { toast } from 'sonner'
import { Button, Card, Eyebrow, SafeImg } from './ui'
import { api } from '../lib/api'
import { claudeReason, money, storyPictures, useClaudeStatus } from '../lib/claude'
import { ago, host } from '../lib/format'
import { useSeconds } from '../lib/useSeconds'
import type { ArticleDetail, ClaudeFeature } from '../lib/types'

const URL_RE = /(https?:\/\/[^\s\])>"']+)/g

/** Notes text with each page address as a link (the brackets Claude puts around them stay). */
function Linked({ text }: { text: string }) {
  const parts = text.split(URL_RE)
  return (
    <>
      {parts.map((p, i) =>
        i % 2 === 1 ? (
          <a key={i} href={p.replace(/[.,;]$/, '')} target="_blank" rel="noreferrer" className="text-accent underline decoration-line underline-offset-2 hover:text-ink">
            {host(p)}
          </a>
        ) : (
          <Fragment key={i}>{p}</Fragment>
        ),
      )}
    </>
  )
}

const goToRewrite = { label: 'Go to Rewrite', onClick: () => document.getElementById('rewrite-panel')?.scrollIntoView({ behavior: 'smooth', block: 'center' }) }

/** Review page: the paid Claude tools for this draft: research the story on the web, and read its photos and
 *  flyers. What Claude finds joins the draft's sources; the text changes only when the editor rewrites. */
export function ClaudeTools({ article, onUpdated }: { article: ArticleDetail; onUpdated: (d: ArticleDetail) => void }) {
  const qc = useQueryClient()
  const status = useClaudeStatus()
  const seconds = useSeconds()
  const spent = () => void qc.invalidateQueries({ queryKey: ['claude'] })

  const research = useMutation({
    mutationFn: () => {
      seconds.start()
      return api.claudeResearch(article.id)
    },
    onSuccess: (d) => {
      onUpdated(d)
      const r = d.fact_check?.claude_research
      toast.success(`Claude found ${r?.facts ?? 0} facts on ${r?.pages.length ?? 0} pages`, {
        description: `Added to the draft's sources (cost ${money(r?.cost ?? 0)}). The text isn't changed yet: rewrite to work them in.`,
        action: goToRewrite,
      })
    },
    onError: (e: Error) => toast.error("Claude's research didn't finish", { description: e.message }),
    onSettled: () => {
      seconds.stop()
      spent()
    },
  })
  const read = useMutation({
    mutationFn: () => {
      seconds.start()
      return api.claudeReadPictures(article.id)
    },
    onSuccess: (d) => {
      onUpdated(d)
      const r = d.fact_check?.picture_reading
      const withText = r?.pictures.filter((p) => p.text || p.facts.length).length ?? 0
      toast.success(`Claude read ${r?.pictures.length ?? 0} ${r?.pictures.length === 1 ? 'picture' : 'pictures'}`, {
        description: withText
          ? `${withText} had text or details: added to the draft's sources (cost ${money(r?.cost ?? 0)}). Rewrite to work them in.`
          : `No text or details in them; each picture got alt text (cost ${money(r?.cost ?? 0)}).`,
        ...(withText ? { action: goToRewrite } : {}),
      })
    },
    onError: (e: Error) => toast.error("Claude couldn't read the pictures", { description: e.message }),
    onSettled: () => {
      seconds.stop()
      spent()
    },
  })

  const s = status.data
  const signedOff = article.status === 'approved' || article.status === 'published'
  const busy = research.isPending || read.isPending
  const pictures = storyPictures(article)
  const why = (feature: ClaudeFeature, extra?: string) =>
    claudeReason(s, feature) ?? (signedOff ? `This article is ${article.status}. Move it back to review first.` : busy ? 'Claude is working on this draft…' : extra)
  const noPictures = pictures.length ? undefined : 'No photos or flyers to read: the news card and AI pictures don’t count.'
  const researchWhy = why('research')
  const readWhy = why('read_pictures', noPictures)
  const bothOff = s?.features.filter((f) => f.key === 'research' || f.key === 'read_pictures').every((f) => !f.on)
  const fc = article.fact_check
  const research_ = fc?.claude_research
  const reading = fc?.picture_reading

  return (
    <Card className="p-5">
      <div className="flex items-baseline justify-between gap-2">
        <Eyebrow>Claude (paid)</Eyebrow>
        {s?.configured && (
          <span className="text-xs text-faint">
            {money(s.month_spent)} of {money(s.limit)} this month
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-faint">
        Claude searches the web and reads the story's pictures. What it finds joins the sources, each fact with its page, and the text changes only when you rewrite.
      </p>
      {s && !s.configured && <p className="mt-2 text-xs text-muted">{s.blocked} See Settings &gt; Claude.</p>}
      {s?.configured && bothOff && <p className="mt-2 text-xs text-muted">Web research and picture reading are switched off in Settings &gt; Claude.</p>}

      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="outline"
          icon={<Globe className="size-3.5" />}
          loading={research.isPending}
          disabled={Boolean(researchWhy)}
          disabledReason={researchWhy ?? undefined}
          tip={{
            title: 'Research the web',
            description: 'Claude searches for this story and reads up to 4 pages: other reports, the organization’s own pages, deadlines and next steps. About 1–2 minutes; usually $0.25–0.50 with Opus, about half with Sonnet.',
          }}
          onClick={() => research.mutate()}
        >
          {research.isPending ? `Researching… ${seconds.value}s` : research_ ? 'Research again' : 'Research the web'}
        </Button>
        <Button
          size="sm"
          variant="outline"
          icon={<ScanText className="size-3.5" />}
          loading={read.isPending}
          disabled={Boolean(readWhy)}
          disabledReason={readWhy ?? undefined}
          tip={{
            title: 'Read the pictures',
            description: `Claude reads the text in the story's photos and flyers (dates, prices, names) and describes each one for its alt text. ${pictures.length} to read; about 1–2 cents.`,
          }}
          onClick={() => read.mutate()}
        >
          {read.isPending ? `Reading… ${seconds.value}s` : `Read the pictures${pictures.length ? ` (${pictures.length})` : ''}`}
        </Button>
      </div>

      {research_ && (
        <details className="mt-4 border-t border-line-soft pt-3">
          <summary className="cursor-pointer text-sm text-ink">
            Web research: {research_.facts} facts from {research_.pages.length} pages
            <span className="text-xs text-faint">
              {' '}
              · {ago(research_.at)} · {research_.searches} searches · {money(research_.cost)}
            </span>
          </summary>
          <div className="mt-2 max-h-96 overflow-y-auto rounded-lg bg-panel-2 p-3 text-xs leading-relaxed whitespace-pre-wrap text-muted">
            <Linked text={research_.notes} />
          </div>
          {research_.pages.length > 0 && (
            <ul className="mt-2 space-y-1">
              {research_.pages.map((p) => (
                <li key={p.url} className="truncate text-xs">
                  <a href={p.url} target="_blank" rel="noreferrer" className="text-muted underline decoration-line underline-offset-2 hover:text-ink">
                    {p.title || host(p.url)}
                  </a>
                  <span className="text-faint"> · {host(p.url)}</span>
                </li>
              ))}
            </ul>
          )}
        </details>
      )}

      {reading && (
        <details className="mt-3 border-t border-line-soft pt-3">
          <summary className="cursor-pointer text-sm text-ink">
            Pictures read: {reading.pictures.length}
            <span className="text-xs text-faint">
              {' '}
              · {ago(reading.at)} · {money(reading.cost)}
            </span>
          </summary>
          <ul className="mt-2 space-y-3">
            {reading.pictures.map((p) => (
              <li key={p.url} className="flex gap-3 text-xs">
                <SafeImg src={p.url} alt={p.shows} className="size-16 shrink-0 rounded-md object-cover" />
                <div className="min-w-0">
                  <p className="text-ink">{p.shows}</p>
                  {p.text && <p className="mt-1 whitespace-pre-wrap text-muted">{p.text}</p>}
                  {p.facts.length > 0 && (
                    <ul className="mt-1 list-disc pl-4 text-muted">
                      {p.facts.map((f, i) => (
                        <li key={i}>{f}</li>
                      ))}
                    </ul>
                  )}
                </div>
              </li>
            ))}
          </ul>
          {reading.not_read.length > 0 && (
            <p className="mt-2 text-xs text-faint">
              Not read: {reading.not_read.map((n) => `${host(n.url)} (${n.why})`).join('; ')}
            </p>
          )}
        </details>
      )}
    </Card>
  )
}
