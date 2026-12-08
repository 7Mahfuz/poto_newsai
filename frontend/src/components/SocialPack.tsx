/**
 * One-click social pack: LinkedIn post, X thread, newsletter blurb and an Instagram carousel, written from an
 * article. Every piece can be edited and copied; the carousel slides are drawn in Potomac24's colours and
 * download as 1080×1350 PNGs ready to post.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { AtSign, BriefcaseBusiness, Check, Copy, Download, Image as ImageIcon, Mail, RefreshCw, Share2, Sparkles } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Modal } from '../pages/workspace/shared'
import { ago, friendlyAiError } from '../lib/format'
import { socialApi } from '../lib/newsroom'
import type { SocialCard, SocialPack } from '../lib/newsroom'
import { Button, Card, Eyebrow, Input, Textarea } from './ui'

type Tab = 'linkedin' | 'x' | 'newsletter' | 'instagram'
const TABS: { key: Tab; label: string; icon: typeof Mail }[] = [
  { key: 'linkedin', label: 'LinkedIn', icon: BriefcaseBusiness },
  { key: 'x', label: 'X thread', icon: AtSign },
  { key: 'newsletter', label: 'Newsletter', icon: Mail },
  { key: 'instagram', label: 'Instagram', icon: ImageIcon },
]
const X_LIMIT = 280
const LINK_TOKEN = '{link}'

/** X counts any link as 23 characters, whatever its length. */
const xLength = (post: string) => [...post.split(LINK_TOKEN).join('x'.repeat(23))].length

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <Button
      size="sm"
      variant="ghost"
      icon={done ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          setDone(true)
          window.setTimeout(() => setDone(false), 1600)
        } catch {
          toast.error("Couldn't copy", { description: 'Your browser blocked the clipboard. Select the text and copy it by hand.' })
        }
      }}
    >
      {done ? 'Copied' : label}
    </Button>
  )
}

// ---- carousel slides ---------------------------------------------------------------------------------------

const W = 1080
const H = 1350
const NAVY = '#003063'
const RED = '#e60000'

function wrap(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string[] {
  const words = text.split(/\s+/).filter(Boolean)
  const lines: string[] = []
  let line = ''
  for (const w of words) {
    const test = line ? `${line} ${w}` : w
    if (ctx.measureText(test).width > maxWidth && line) {
      lines.push(line)
      line = w
    } else line = test
  }
  if (line) lines.push(line)
  return lines
}

/** Largest font size (down to `min`) at which the text fits in `maxLines` lines. */
function fit(ctx: CanvasRenderingContext2D, text: string, font: (px: number) => string, start: number, min: number, maxWidth: number, maxLines: number) {
  for (let px = start; px >= min; px -= 4) {
    ctx.font = font(px)
    const lines = wrap(ctx, text, maxWidth)
    if (lines.length <= maxLines) return { px, lines }
  }
  ctx.font = font(min)
  return { px: min, lines: wrap(ctx, text, maxWidth).slice(0, maxLines) }
}

const display = (px: number, weight = 800) => `${weight} ${px}px 'Bricolage Grotesque', 'Inter', system-ui, sans-serif`
const sans = (px: number, weight = 500) => `${weight} ${px}px 'Inter', system-ui, sans-serif`

function drawSlide(canvas: HTMLCanvasElement, card: SocialCard, index: number, total: number) {
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')!
  const pad = 96
  const width = W - pad * 2
  const dark = card.kind !== 'quote'
  // Background: navy with a soft diagonal light; quote slides are paper white.
  const g = ctx.createLinearGradient(0, 0, W, H)
  if (dark) {
    g.addColorStop(0, '#00408a')
    g.addColorStop(1, NAVY)
  } else {
    g.addColorStop(0, '#ffffff')
    g.addColorStop(1, '#eef2f8')
  }
  ctx.fillStyle = g
  ctx.fillRect(0, 0, W, H)
  ctx.globalAlpha = dark ? 0.07 : 0.05
  ctx.fillStyle = dark ? '#ffffff' : NAVY
  for (let i = 0; i < 6; i++) {
    ctx.beginPath()
    ctx.arc(W - 120, 160, 180 + i * 120, 0, Math.PI * 2)
    ctx.lineWidth = 2
    ctx.strokeStyle = ctx.fillStyle
    ctx.stroke()
  }
  ctx.globalAlpha = 1
  const ink = dark ? '#ffffff' : NAVY
  const soft = dark ? 'rgba(255,255,255,0.78)' : 'rgba(0,48,99,0.75)'

  // Masthead.
  ctx.fillStyle = RED
  ctx.fillRect(pad, pad, 14, 64)
  ctx.fillStyle = ink
  ctx.font = display(44, 800)
  ctx.textBaseline = 'middle'
  ctx.fillText('POTOMAC24', pad + 34, pad + 34)
  ctx.font = sans(30, 600)
  ctx.textAlign = 'right'
  ctx.fillStyle = soft
  ctx.fillText(`${index + 1}/${total}`, W - pad, pad + 34)
  ctx.textAlign = 'left'
  ctx.textBaseline = 'alphabetic'

  let y = 360
  if (card.kind === 'number' && card.big) {
    const big = fit(ctx, card.big, (px) => display(px, 800), 260, 120, width, 1)
    ctx.font = display(big.px, 800)
    ctx.fillStyle = '#ffffff'
    y = 560
    ctx.fillText(big.lines[0], pad, y)
    ctx.fillStyle = RED
    ctx.fillRect(pad, y + 40, 120, 10)
    y += 150
  } else if (card.kind === 'quote') {
    ctx.fillStyle = RED
    ctx.font = display(300, 800)
    ctx.fillText('“', pad - 14, 470)
    y = 520
  }

  if (card.title && card.kind !== 'quote') {
    const t = fit(ctx, card.title, (px) => display(px, 800), card.kind === 'hook' ? 104 : 76, 52, width, card.kind === 'hook' ? 5 : 3)
    ctx.font = display(t.px, 800)
    ctx.fillStyle = ink
    for (const line of t.lines) {
      ctx.fillText(line, pad, y)
      y += t.px * 1.08
    }
    y += 30
  }
  if (card.text) {
    const isQuote = card.kind === 'quote'
    const t = fit(ctx, card.text, (px) => (isQuote ? display(px, 700) : sans(px, 500)), isQuote ? 76 : 50, isQuote ? 44 : 34, width, isQuote ? 8 : 7)
    ctx.font = isQuote ? display(t.px, 700) : sans(t.px, 500)
    ctx.fillStyle = isQuote ? NAVY : soft
    for (const line of t.lines) {
      ctx.fillText(line, pad, y)
      y += t.px * 1.3
    }
  }
  if (card.kind === 'quote' && card.credit) {
    y += 30
    ctx.fillStyle = RED
    ctx.fillRect(pad, y - 12, 60, 6)
    ctx.font = sans(40, 700)
    ctx.fillStyle = NAVY
    ctx.fillText(card.credit, pad + 84, y)
  }

  // Footer.
  ctx.font = sans(30, 600)
  ctx.fillStyle = soft
  ctx.fillText(card.kind === 'next' || index === total - 1 ? 'Full story: link in bio · potomac24.com' : 'Swipe →', pad, H - pad)
}

function Slide({ card, index, total }: { card: SocialCard; index: number; total: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    let alive = true
    document.fonts.ready.then(() => alive && drawSlide(c, card, index, total))
    return () => {
      alive = false
    }
  }, [card, index, total])
  const download = () => {
    const c = ref.current
    if (!c) return
    const a = document.createElement('a')
    a.href = c.toDataURL('image/png')
    a.download = `potomac24-slide-${index + 1}.png`
    a.click()
  }
  return (
    <figure className="group relative">
      <canvas ref={ref} className="aspect-[4/5] w-full rounded-xl shadow-[0_12px_30px_-16px_rgba(0,0,0,0.5)]" />
      <button
        type="button"
        onClick={download}
        className="absolute right-2 top-2 rounded-lg bg-black/55 p-1.5 text-white opacity-0 transition-opacity group-hover:opacity-100 focus-visible:opacity-100"
        aria-label={`Download slide ${index + 1}`}
      >
        <Download className="size-4" />
      </button>
    </figure>
  )
}

// ---- the window --------------------------------------------------------------------------------------------

export function SocialPackDialog({ articleId, headline, open, onClose }: { articleId: number; headline: string; open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const pack = useQuery({ queryKey: ['social', articleId], queryFn: () => socialApi.get(articleId), enabled: open })
  const [tab, setTab] = useState<Tab>('linkedin')
  const [note, setNote] = useState('')
  const [link, setLink] = useState('')
  // The editor's unsaved changes, on top of the saved pack (null = nothing changed).
  const [edits, setEdits] = useState<SocialPack | null>(null)
  const draft = edits ?? pack.data ?? null
  const setDraft = (p: SocialPack) => setEdits(p)

  const make = useMutation({
    mutationFn: () => socialApi.make(articleId, note.trim() || null),
    onSuccess: (p) => {
      qc.setQueryData(['social', articleId], p)
      setEdits(null)
      toast.success('Social pack ready', { description: 'LinkedIn, X, newsletter and Instagram. Edit anything before you post.' })
    },
    onError: (e: Error) => toast.error("The social pack wasn't written", { description: friendlyAiError(e.message) }),
  })
  const save = useMutation({
    mutationFn: (p: SocialPack) => socialApi.save(articleId, { linkedin: p.linkedin, x_thread: p.x_thread, newsletter: p.newsletter, instagram_caption: p.instagram_caption }),
    onSuccess: (p) => {
      qc.setQueryData(['social', articleId], p)
      setEdits(null)
      toast.success('Edits saved')
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })

  const withLink = (text: string) => (link.trim() ? text.split(LINK_TOKEN).join(link.trim()) : text)
  const dirty = !!edits && !!pack.data && JSON.stringify(edits) !== JSON.stringify(pack.data)
  const p = draft

  return (
    <Modal open={open} onClose={onClose} wide title={<span className="inline-flex items-center gap-2"><Share2 className="size-5 text-accent" /> Social pack</span>}>
      <div className="p-5">
        <p className="truncate text-sm text-muted">From “{headline}”</p>
        {pack.isLoading ? (
          <p className="mt-6 text-sm text-faint">Loading…</p>
        ) : !p ? (
          <Card className="mt-4 p-6 text-center">
            <Sparkles className="mx-auto size-8 text-accent" />
            <h3 className="display mt-3 text-xl font-semibold">Turn this story into ready-to-post content</h3>
            <p className="mx-auto mt-1 max-w-lg text-sm text-muted">
              A LinkedIn post, an X thread, a newsletter blurb and an Instagram carousel in Potomac24's colours. The AI uses only what the
              article says, and every quote on a slide is checked against the article.
            </p>
            <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional: tone or audience (e.g. for founders, upbeat)" className="mx-auto mt-4 max-w-md" maxLength={500} />
            <Button variant="primary" className="mt-4" icon={<Sparkles className="size-4" />} loading={make.isPending} onClick={() => make.mutate()}>
              {make.isPending ? 'Writing… (up to a couple of minutes)' : 'Make the social pack'}
            </Button>
          </Card>
        ) : (
          <>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <div className="flex rounded-xl border border-line bg-panel-2/50 p-1" role="tablist">
                {TABS.map((t) => (
                  <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => setTab(t.key)} className={clsx('inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm', tab === t.key ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink')}>
                    <t.icon className="size-4" /> {t.label}
                  </button>
                ))}
              </div>
              <span className="flex-1" />
              <Input value={link} onChange={(e) => setLink(e.target.value)} placeholder="Story link (fills in {link})" className="h-8 w-64 text-xs" aria-label="Link to the published story" />
            </div>

            <div className="mt-4 min-h-[420px]">
              {tab === 'linkedin' && (
                <div className="grid gap-4 md:grid-cols-2">
                  <Textarea value={p.linkedin} rows={16} onChange={(e) => setDraft({ ...p, linkedin: e.target.value })} aria-label="LinkedIn post" />
                  <div className="rounded-xl border border-line-soft bg-panel p-4">
                    <div className="flex items-center gap-2.5">
                      <span className="grid size-10 place-items-center rounded-full bg-[#003063] text-xs font-bold text-white">P24</span>
                      <div><p className="text-sm font-semibold">Potomac24</p><p className="text-xs text-faint">Regional innovation news · now</p></div>
                    </div>
                    <p className="mt-3 whitespace-pre-line text-sm leading-relaxed">{withLink(p.linkedin)}</p>
                    <div className="mt-3 flex items-center justify-between border-t border-line-soft pt-2 text-xs text-faint">
                      <span>{p.linkedin.split(/\s+/).filter(Boolean).length} words · first line shows before “see more”</span>
                      <CopyButton text={withLink(p.linkedin)} />
                    </div>
                  </div>
                </div>
              )}

              {tab === 'x' && (
                <div className="space-y-3">
                  {p.x_thread.map((post, i) => {
                    const len = xLength(post)
                    return (
                      <div key={i} className="flex gap-3">
                        <div className="flex flex-col items-center">
                          <span className="grid size-9 place-items-center rounded-full bg-[#003063] text-[0.625rem] font-bold text-white">P24</span>
                          {i < p.x_thread.length - 1 && <span className="mt-1 w-0.5 flex-1 bg-line" />}
                        </div>
                        <div className="min-w-0 flex-1 pb-1">
                          <Textarea value={post} rows={3} onChange={(e) => setDraft({ ...p, x_thread: p.x_thread.map((x, j) => (j === i ? e.target.value : x)) })} aria-label={`Post ${i + 1}`} />
                          <div className="mt-1 flex items-center justify-between text-xs">
                            <span className={clsx('font-mono', len > X_LIMIT ? 'text-danger' : 'text-faint')}>{i + 1}/{p.x_thread.length} · {len}/{X_LIMIT}{len > X_LIMIT ? ' · too long for X' : ''}</span>
                            <CopyButton text={withLink(post)} />
                          </div>
                        </div>
                      </div>
                    )
                  })}
                  <div className="flex justify-end"><CopyButton text={p.x_thread.map(withLink).join('\n\n')} label="Copy the whole thread" /></div>
                </div>
              )}

              {tab === 'newsletter' && (
                <div className="mx-auto max-w-xl space-y-3">
                  <Input value={p.newsletter.headline} onChange={(e) => setDraft({ ...p, newsletter: { ...p.newsletter, headline: e.target.value } })} className="display text-lg font-semibold" aria-label="Newsletter headline" />
                  <Textarea value={p.newsletter.blurb} rows={6} onChange={(e) => setDraft({ ...p, newsletter: { ...p.newsletter, blurb: e.target.value } })} aria-label="Newsletter blurb" />
                  <div className="flex justify-end gap-1">
                    <CopyButton text={`${p.newsletter.headline}\n\n${withLink(p.newsletter.blurb)}${link ? `\n\nRead more: ${link}` : ''}`} label="Copy as text" />
                    <CopyButton text={`<h3>${p.newsletter.headline}</h3>\n<p>${withLink(p.newsletter.blurb)}${link ? ` <a href="${link}">Read more</a>` : ''}</p>`} label="Copy as HTML" />
                  </div>
                </div>
              )}

              {tab === 'instagram' && (
                <div className="space-y-4">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                    {p.cards.map((c, i) => <Slide key={`${i}-${c.title}-${c.text}`} card={c} index={i} total={p.cards.length} />)}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs text-faint">Slides are 1080×1350 (Instagram portrait). Hover a slide to download it, or download all.</p>
                    <Button
                      size="sm"
                      icon={<Download className="size-3.5" />}
                      onClick={() => {
                        p.cards.forEach((c, i) => {
                          const canvas = document.createElement('canvas')
                          drawSlide(canvas, c, i, p.cards.length)
                          window.setTimeout(() => {
                            const a = document.createElement('a')
                            a.href = canvas.toDataURL('image/png')
                            a.download = `potomac24-slide-${i + 1}.png`
                            a.click()
                          }, i * 350)
                        })
                      }}
                    >
                      Download all slides
                    </Button>
                  </div>
                  <Eyebrow>Caption</Eyebrow>
                  <Textarea value={p.instagram_caption} rows={6} onChange={(e) => setDraft({ ...p, instagram_caption: e.target.value })} aria-label="Instagram caption" />
                  <div className="flex justify-end"><CopyButton text={p.instagram_caption} label="Copy caption" /></div>
                </div>
              )}
            </div>

            {p.hashtags.length > 0 && <p className="mt-2 text-xs text-faint">Suggested hashtags: {p.hashtags.join(' ')}</p>}
            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line-soft pt-4">
              <span className="text-xs text-faint">{p.edited ? 'Edited by you' : 'Written by AI'}{p.created_at ? ` · ${ago(p.created_at)}` : ''}</span>
              <span className="flex-1" />
              <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for a new version (optional)" className="h-8 w-60 text-xs" maxLength={500} />
              <Button size="sm" variant="ghost" icon={<RefreshCw className="size-3.5" />} loading={make.isPending} onClick={() => make.mutate()} disabled={dirty} disabledReason="Save or undo your edits first" tip={{ title: 'Write a new version', description: 'Replaces the whole pack, using the article as it is now.' }}>
                New version
              </Button>
              {dirty && <Button size="sm" variant="ghost" onClick={() => setEdits(null)}>Undo edits</Button>}
              <Button size="sm" variant="primary" loading={save.isPending} disabled={!dirty} disabledReason="Nothing changed" onClick={() => draft && save.mutate(draft)}>Save edits</Button>
            </div>
          </>
        )}
      </div>
    </Modal>
  )
}

/** The card on the Review page that opens the social pack. */
export function SocialPackCard({ articleId, headline }: { articleId: number; headline: string }) {
  const [open, setOpen] = useState(false)
  const pack = useQuery({ queryKey: ['social', articleId], queryFn: () => socialApi.get(articleId) })
  return (
    <Card className="p-5">
      <Eyebrow className="flex items-center gap-1.5"><Share2 className="size-3.5" /> Social pack</Eyebrow>
      <p className="mt-2 text-sm text-muted">
        {pack.data ? `Ready: LinkedIn, ${pack.data.x_thread.length}-post X thread, newsletter blurb and ${pack.data.cards.length} Instagram slides.` : 'LinkedIn post, X thread, newsletter blurb and Instagram slides from this story, in one click.'}
      </p>
      <Button className="mt-3 w-full" variant={pack.data ? 'outline' : 'primary'} icon={<Sparkles className="size-4" />} onClick={() => setOpen(true)} tip={{ title: pack.data ? 'Open the social pack' : 'Make the social pack', description: 'Uses only what the article says. Edit and copy each piece, download the slides.', effect: 'ai' }}>
        {pack.data ? 'Open social pack' : 'Make social pack'}
      </Button>
      {open && <SocialPackDialog articleId={articleId} headline={headline} open={open} onClose={() => setOpen(false)} />}
    </Card>
  )
}
