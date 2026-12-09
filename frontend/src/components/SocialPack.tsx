/**
 * One-click social pack: LinkedIn post, X thread, newsletter blurb and an Instagram carousel, written from an
 * article. Every piece can be edited and copied; the carousel slides are drawn in Potomac24's colours and
 * download as 1080×1350 PNGs ready to post.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { AtSign, BriefcaseBusiness, Camera, Check, Copy, Download, Image as ImageIcon, ImageOff, Mail, RefreshCw, Share2, Sparkles, Wand2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Modal } from '../pages/workspace/shared'
import { ago, friendlyAiError } from '../lib/format'
import { socialApi } from '../lib/newsroom'
import type { SocialCard, SocialImage, SocialPack } from '../lib/newsroom'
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

/** Draw `img` to fill the box (cropped, centred), like CSS object-fit: cover. */
function cover(ctx: CanvasRenderingContext2D, img: CanvasImageSource & { width: number; height: number }, x: number, y: number, w: number, h: number) {
  const scale = Math.max(w / img.width, h / img.height)
  const sw = w / scale
  const sh = h / scale
  ctx.drawImage(img, (img.width - sw) / 2, (img.height - sh) / 2, sw, sh, x, y, w, h)
}

/** The photo credit, small, in the bottom-right corner. */
function creditLine(ctx: CanvasRenderingContext2D, text: string, w: number, h: number, pad: number, px: number) {
  if (!text) return
  ctx.font = sans(px, 500)
  ctx.textAlign = 'right'
  ctx.fillStyle = 'rgba(255,255,255,0.7)'
  ctx.fillText(text.length > 70 ? `${text.slice(0, 69)}…` : text, w - pad, h - pad)
  ctx.textAlign = 'left'
}

/** The pack's picture, ready to draw: null while it loads or when there is none. */
export type SlidePhoto = { img: HTMLImageElement; credit: string } | null

function drawSlide(canvas: HTMLCanvasElement, card: SocialCard, index: number, total: number, photo: SlidePhoto = null) {
  canvas.width = W
  canvas.height = H
  const ctx = canvas.getContext('2d')!
  const pad = 96
  const width = W - pad * 2
  const dark = card.kind !== 'quote'
  // The first slide carries the story's picture, darkened so the white words stay readable.
  const withPhoto = !!photo && index === 0 && dark
  if (withPhoto) {
    cover(ctx, photo.img, 0, 0, W, H)
    const shade = ctx.createLinearGradient(0, 0, 0, H)
    shade.addColorStop(0, 'rgba(0,24,56,0.55)')
    shade.addColorStop(0.45, 'rgba(0,24,56,0.45)')
    shade.addColorStop(1, 'rgba(0,24,56,0.92)')
    ctx.fillStyle = shade
    ctx.fillRect(0, 0, W, H)
  } else {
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
  }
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

  // With a photo, the words sit low on the slide so the picture shows above them.
  let y = withPhoto ? 760 : 360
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
  if (withPhoto) creditLine(ctx, photo.credit, W, H, pad, 24)
}

/** A share image for a link post (LinkedIn 1200×627, X 1600×900): the picture, the headline, the masthead. */
function drawShare(canvas: HTMLCanvasElement, w: number, h: number, headline: string, photo: SlidePhoto) {
  canvas.width = w
  canvas.height = h
  const ctx = canvas.getContext('2d')!
  const u = w / 1200 // sizes below are for a 1200-wide image
  const pad = 56 * u
  if (photo) {
    cover(ctx, photo.img, 0, 0, w, h)
  } else {
    const g = ctx.createLinearGradient(0, 0, w, h)
    g.addColorStop(0, '#00408a')
    g.addColorStop(1, NAVY)
    ctx.fillStyle = g
    ctx.fillRect(0, 0, w, h)
  }
  const shade = ctx.createLinearGradient(0, 0, 0, h)
  shade.addColorStop(0, 'rgba(0,24,56,0.35)')
  shade.addColorStop(0.4, 'rgba(0,24,56,0.15)')
  shade.addColorStop(1, 'rgba(0,24,56,0.94)')
  ctx.fillStyle = shade
  ctx.fillRect(0, 0, w, h)

  ctx.fillStyle = RED
  ctx.fillRect(pad, pad, 10 * u, 46 * u)
  ctx.fillStyle = '#ffffff'
  ctx.font = display(32 * u, 800)
  ctx.textBaseline = 'middle'
  ctx.fillText('POTOMAC24', pad + 26 * u, pad + 24 * u)
  ctx.textBaseline = 'alphabetic'

  const t = fit(ctx, headline, (px) => display(px, 800), 64 * u, 34 * u, w - pad * 2, 3)
  ctx.font = display(t.px, 800)
  ctx.fillStyle = '#ffffff'
  let y = h - pad - 34 * u - (t.lines.length - 1) * t.px * 1.1
  for (const line of t.lines) {
    ctx.fillText(line, pad, y)
    y += t.px * 1.1
  }
  ctx.font = sans(20 * u, 600)
  ctx.fillStyle = 'rgba(255,255,255,0.75)'
  ctx.fillText('potomac24.com', pad, h - pad + 6 * u)
  if (photo) creditLine(ctx, photo.credit, w, h + 6 * u, pad, 15 * u)
}

function downloadCanvas(canvas: HTMLCanvasElement, name: string) {
  const a = document.createElement('a')
  a.href = canvas.toDataURL('image/jpeg', 0.92)
  a.download = name
  a.click()
}

/** Load a picture file as an image the canvas can draw (and still export: a blob URL is our own origin). */
function loadImage(blob: Blob): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error("The picture file couldn't be read."))
    img.src = URL.createObjectURL(blob)
  })
}

/** The pack's picture, fetched through our API (a photo from another site can't be saved off a canvas). */
function usePackPhoto(articleId: number, pic: SocialImage | null | undefined): { photo: SlidePhoto; loading: boolean; failed: boolean } {
  const img = useQuery({
    queryKey: ['social-photo', articleId, pic?.url],
    queryFn: async () => loadImage(await socialApi.photo(articleId, pic!.url)),
    enabled: !!pic?.url,
    staleTime: Infinity,
    retry: 1,
  })
  const credit = pic?.credit ? (pic.kind === 'ai' ? pic.credit : `Photo: ${pic.credit}`) : ''
  const photo = useMemo<SlidePhoto>(() => (img.data ? { img: img.data, credit } : null), [img.data, credit])
  return { photo, loading: img.isLoading, failed: img.isError }
}

/** A share image shown at preview size, with a download button. */
function ShareImage({ w, h, headline, photo, name, label }: { w: number; h: number; headline: string; photo: SlidePhoto; name: string; label: string }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    let alive = true
    document.fonts.ready.then(() => alive && drawShare(c, w, h, headline, photo))
    return () => {
      alive = false
    }
  }, [w, h, headline, photo])
  return (
    <figure className="space-y-1.5">
      <canvas ref={ref} className="w-full rounded-lg border border-line-soft" style={{ aspectRatio: `${w} / ${h}` }} />
      <figcaption className="flex items-center justify-between gap-2 text-xs text-faint">
        <span>{label} · {w}×{h}</span>
        <Button size="sm" variant="ghost" icon={<Download className="size-3.5" />} onClick={() => ref.current && downloadCanvas(ref.current, name)}>
          Download image
        </Button>
      </figcaption>
    </figure>
  )
}

function Slide({ card, index, total, photo }: { card: SocialCard; index: number; total: number; photo: SlidePhoto }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const c = ref.current
    if (!c) return
    let alive = true
    document.fonts.ready.then(() => alive && drawSlide(c, card, index, total, photo))
    return () => {
      alive = false
    }
  }, [card, index, total, photo])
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

// ---- the picture ----------------------------------------------------------------------------------------------

/** Which picture the pack uses: the draft's original photo or a new AI-made one, with a preview. */
function PictureBar({ pic, photo, loading, failed, pending, onChoose }: {
  pic: SocialImage | null
  photo: SlidePhoto
  loading: boolean
  failed: boolean
  pending?: SocialImage['kind']
  onChoose: (kind: SocialImage['kind']) => void
}) {
  const busy = pending !== undefined
  return (
    <div className="mt-3 flex flex-wrap items-center gap-3 rounded-xl border border-line-soft bg-panel-2/40 p-3">
      <div className="grid h-14 w-24 shrink-0 place-items-center overflow-hidden rounded-lg bg-panel">
        {photo ? <img src={photo.img.src} alt="" className="size-full object-cover" /> : loading ? <span className="text-[0.6875rem] text-faint">Loading…</span> : <ImageOff className="size-5 text-faint" />}
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">
          {!pic ? 'No picture yet' : pic.kind === 'ai' ? 'AI-made picture' : 'Original photo'}
        </p>
        <p className="truncate text-xs text-faint">
          {failed
            ? "The picture couldn't be loaded, so the images use plain Potomac24 colours. Try the other option."
            : !pic
            ? 'Choose the original photo or have the AI make one. It goes on the first slide and the share images.'
            : pic.credit || 'No credit given'}
        </p>
      </div>
      <div className="flex rounded-xl border border-line bg-panel p-1">
        <Button
          size="sm"
          variant={pic?.kind === 'original' ? 'primary' : 'ghost'}
          icon={<Camera className="size-3.5" />}
          loading={pending === 'original'}
          disabled={busy}
          disabledReason="Wait for the picture being made"
          tip={{ title: 'Use the original photo', description: "The photo chosen in this draft's Image panel." }}
          onClick={() => onChoose('original')}
        >
          Original
        </Button>
        <Button
          size="sm"
          variant={pic?.kind === 'ai' ? 'primary' : 'ghost'}
          icon={<Wand2 className="size-3.5" />}
          loading={pending === 'ai'}
          disabled={busy}
          disabledReason="Wait for the picture being made"
          tip={{ title: pic?.kind === 'ai' ? 'Make another AI picture' : 'Make an AI picture', description: "A new picture made from the draft's photo (or from the headline when there is none). Takes up to a minute.", effect: 'ai' }}
          onClick={() => onChoose('ai')}
        >
          {pending === 'ai' ? 'Making… (up to a minute)' : pic?.kind === 'ai' ? 'New AI picture' : 'AI-made'}
        </Button>
      </div>
    </div>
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

  const picture = useMutation({
    mutationFn: (kind: SocialImage['kind']) => socialApi.setImage(articleId, kind),
    onSuccess: (p, kind) => {
      // Keep any unsaved text edits; only the picture changes.
      qc.setQueryData(['social', articleId], p)
      setEdits((e) => (e ? { ...e, image: p.image } : e))
      qc.invalidateQueries({ queryKey: ['article', articleId] })
      toast.success(kind === 'ai' ? 'AI picture ready' : 'Using the original photo', {
        description: kind === 'ai' ? 'It is on the slides and share images, and was added to the Image panel too.' : 'It is on the slides and share images.',
      })
    },
    onError: (e: Error, kind) =>
      toast.error(kind === 'ai' ? "The AI picture wasn't made" : "Couldn't use the original photo", { description: friendlyAiError(e.message) }),
  })
  const pic = draft?.image ?? null
  const { photo, loading: photoLoading, failed: photoFailed } = usePackPhoto(articleId, pic)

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

            <PictureBar
              pic={pic}
              photo={photo}
              loading={photoLoading}
              failed={photoFailed}
              pending={picture.isPending ? picture.variables : undefined}
              onChoose={(kind) => picture.mutate(kind)}
            />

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
                    <div className="mt-3">
                      <ShareImage w={1200} h={627} headline={headline} photo={photo} name="potomac24-linkedin.jpg" label="LinkedIn image" />
                    </div>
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
                  <div className="max-w-xl">
                    <p className="mb-1.5 text-xs text-faint">Attach this to the first post:</p>
                    <ShareImage w={1600} h={900} headline={headline} photo={photo} name="potomac24-x.jpg" label="X image" />
                  </div>
                </div>
              )}

              {tab === 'newsletter' && (
                <div className="mx-auto max-w-xl space-y-3">
                  <ShareImage w={1200} h={627} headline={p.newsletter.headline || headline} photo={photo} name="potomac24-newsletter.jpg" label="Newsletter image" />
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
                    {p.cards.map((c, i) => <Slide key={`${i}-${c.title}-${c.text}`} card={c} index={i} total={p.cards.length} photo={photo} />)}
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs text-faint">Slides are 1080×1350 (Instagram portrait). The first slide carries the picture. Hover a slide to download it, or download all.</p>
                    <Button
                      size="sm"
                      icon={<Download className="size-3.5" />}
                      onClick={() => {
                        p.cards.forEach((c, i) => {
                          const canvas = document.createElement('canvas')
                          drawSlide(canvas, c, i, p.cards.length, photo)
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
