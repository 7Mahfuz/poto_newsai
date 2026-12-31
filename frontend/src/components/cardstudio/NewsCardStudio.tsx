import { useMutation } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Check, Download, ImageOff, LayoutTemplate, LoaderCircle, ShieldAlert, X } from 'lucide-react'
import { useDeferredValue, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { api } from '../../lib/api'
import { toBase64 } from '../../lib/files'
import type { ArticleDetail, ImageCandidate } from '../../lib/types'
import { Tip } from '../Tooltip'
import { Button, Field, Input, SafeImg, Select, Textarea, Toggle } from '../ui'
import { CardCanvas, resolveLook } from './CardCanvas'
import type { CardLook } from './CardCanvas'
import { cardToJpeg, embeddedFontCss, fontsFor, loadPreviewFonts, pictureDataUrl } from './render'
import { ACCENTS, BORDERS, FONTS, SIZES, templateById, TEMPLATES } from './templates'
import type { BorderId, CardData, CardSize } from './templates'

const PREFS_KEY = 'newsai.cardStudio'
const DEFAULT_LOOK: CardLook = { size: 'wide', font: '', border: '', accent: '' }

/** The editor's last template and look, so their favourite style is ready next time. */
function loadPrefs(): { template: string; look: CardLook } {
  try {
    const p = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}')
    return { template: typeof p.template === 'string' ? p.template : 'classic', look: { ...DEFAULT_LOOK, ...(p.look ?? {}) } }
  } catch {
    return { template: 'classic', look: DEFAULT_LOOK }
  }
}

const today = () => new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' }).format(new Date())

/** Pictures that can go on a card: real photos and AI pictures, not other cards. */
const photoChoices = (article: ArticleDetail) =>
  (article.image_candidates ?? []).filter((c) => c.provider !== 'card' && c.provider !== 'design' && !c.stock)

/** Re-fit headlines and redraw previews when web fonts finish loading (letter widths change). */
function useFontsTick(active: boolean) {
  const [tick, setTick] = useState(0)
  useEffect(() => {
    if (!active) return
    let alive = true
    const bump = () => alive && setTick((t) => t + 1)
    loadPreviewFonts().then(() => document.fonts.ready).then(bump)
    document.fonts.addEventListener('loadingdone', bump)
    return () => {
      alive = false
      document.fonts.removeEventListener('loadingdone', bump)
    }
  }, [active])
  return tick
}

/** The width of an element, kept up to date. */
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    ro.observe(el)
    setWidth(el.getBoundingClientRect().width)
    return () => ro.disconnect()
  }, [])
  return [ref, width] as const
}

/** A card shown smaller, in the whole width it is given: never cut off, whatever the screen. */
function Scaled({ w, h, children }: { w: number; h: number; children: ReactNode }) {
  const [box, width] = useWidth<HTMLSpanElement>()
  return (
    <span ref={box} className="pointer-events-none block w-full overflow-hidden" style={{ aspectRatio: `${w} / ${h}` }}>
      <span className="block" style={{ transform: `scale(${width / w})`, transformOrigin: 'top left', width: w, height: h }}>
        {children}
      </span>
    </span>
  )
}

/**
 * The news card studio: a news card from a template (layout, fonts, border, colours), the story's headline and
 * one of its pictures, drawn in HTML and CSS and saved as a JPEG in the browser. No AI.
 */
export function NewsCardStudio({ article, open, onClose, onUpdated }: { article: ArticleDetail; open: boolean; onClose: () => void; onUpdated: (d: ArticleDetail) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = dialog.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      aria-labelledby="card-studio-title"
      className="m-auto h-[min(56rem,calc(100vh-2rem))] w-[min(80rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      {open && <Studio article={article} onClose={onClose} onUpdated={onUpdated} />}
    </dialog>
  )
}

function Studio({ article, onClose, onUpdated }: { article: ArticleDetail; onClose: () => void; onUpdated: (d: ArticleDetail) => void }) {
  const [prefs] = useState(loadPrefs)
  const [templateId, setTemplateId] = useState(prefs.template)
  const [look, setLook] = useState<CardLook>(prefs.look)
  const template = templateById(templateId)
  const { w, h } = SIZES[look.size]
  useEffect(() => {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify({ template: templateId, look }))
    } catch {
      /* storage unavailable: nothing to remember */
    }
  }, [templateId, look])

  const card = (article.image_candidates ?? []).find((c) => c.provider === 'card')
  const [headline, setHeadline] = useState(article.headline)
  const [label, setLabel] = useState(card?.card?.label ?? article.category ?? '')
  const [org, setOrg] = useState(card?.card?.org_name ?? '')
  const [date, setDate] = useState(today())
  const logoUrl = card?.card?.logo_url ?? null
  const [showLogo, setShowLogo] = useState(Boolean(logoUrl))

  // Pictures: fetched through the API once each, kept as data: addresses for the card.
  const choices = photoChoices(article)
  const current = choices.find((c) => c.url === article.image_url)
  const [photoUrl, setPhotoUrl] = useState<string | null>(current?.url ?? choices.find((c) => c.provider === 'source' || c.provider === 'company')?.url ?? null)
  const [pictures, setPictures] = useState<Record<string, string>>({})
  const want = [photoUrl, showLogo ? logoUrl : null].filter((u): u is string => Boolean(u) && !pictures[u!])
  const next = want[0]
  /** The picture being fetched now (it shows once it is in `pictures`). */
  const loading = next ?? null
  useEffect(() => {
    if (!next) return
    let alive = true
    api
      .cardPhoto(article.id, next)
      .then((blob) => pictureDataUrl(blob))
      .then((data) => alive && setPictures((p) => ({ ...p, [next]: data })))
      .catch((e: Error) => {
        if (!alive) return
        if (next === logoUrl) {
          setShowLogo(false)
          toast.error("The organization's logo couldn't be loaded", { description: e.message })
        } else {
          setPhotoUrl(null)
          toast.error("That picture couldn't be put on the card", { description: `${e.message} The card is shown without a picture.` })
        }
      })
    return () => {
      alive = false
    }
  }, [next, article.id, logoUrl])

  const data: CardData = {
    headline: headline.trim() || 'Your headline here',
    label: label.trim(),
    org: org.trim(),
    date: date.trim(),
    photo: photoUrl ? pictures[photoUrl] ?? null : null,
    logo: showLogo && logoUrl ? pictures[logoUrl] ?? null : null,
  }
  const galleryData = useDeferredValue(data)
  const fontsTick = useFontsTick(true)
  const [fits, setFits] = useState(true)

  const [previewBox, previewWidth] = useWidth<HTMLDivElement>()
  const scale = previewWidth ? Math.min(previewWidth / w, (window.innerHeight * 0.52) / h) : 0.5
  const cardEl = useRef<HTMLDivElement>(null)

  const photo = choices.find((c) => c.url === photoUrl)
  const photoNeedsRights = photo && !photo.safe && !photo.rights_confirmed

  const makeJpeg = async () => {
    const node = cardEl.current
    if (!node) throw new Error('The card is not ready yet.')
    const { head, body } = resolveLook(template, look)
    let fontCss = ''
    try {
      fontCss = await embeddedFontCss(fontsFor(head, body), [data.headline, data.label, data.org, data.date].join(' '))
    } catch {
      toast.warning('Fonts could not be downloaded', { description: 'The card was saved with standard fonts. Check the connection and try again for the chosen fonts.' })
    }
    return cardToJpeg(node, w, h, fontCss)
  }

  const use = useMutation({
    mutationFn: async () => {
      const blob = await makeJpeg()
      const up = await api.uploadImage(`news-card-${template.id}.jpg`, await toBase64(blob))
      return api.useDesignedCard(article.id, up.id, template.id, photo ? photo.url : undefined)
    },
    onSuccess: (d) => {
      onUpdated(d)
      toast.success('News card saved', {
        description: photoNeedsRights
          ? "It is now the article image. Its photo is another outlet's: confirm rights before approving."
          : 'It is now the article image. Click another thumbnail to switch back.',
      })
      onClose()
    },
    onError: (e: Error) => toast.error("The card wasn't saved", { description: e.message }),
  })
  const download = useMutation({
    mutationFn: makeJpeg,
    onSuccess: (blob) => {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `potomac24-card-${template.id}-${look.size}.jpg`
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
    },
    onError: (e: Error) => toast.error("The card wasn't downloaded", { description: e.message }),
  })
  const busy = use.isPending || download.isPending
  const notReady = !headline.trim()
    ? 'Write a headline first.'
    : loading
      ? 'Wait a moment: a picture is still loading.'
      : undefined

  const setLookPart = <K extends keyof CardLook>(k: K, v: CardLook[K]) => setLook((l) => ({ ...l, [k]: v }))

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between gap-3 border-b border-line-soft px-5 py-3">
        <div className="min-w-0">
          <h2 id="card-studio-title" className="display flex items-center gap-2 text-lg font-semibold">
            <LayoutTemplate className="size-5 text-accent" /> Design a news card
          </h2>
          <p className="text-xs text-muted">Pick a template, then change the picture, text, font, border and colour. Made in your browser, no AI.</p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClose} icon={<X className="size-4" />} tip={{ title: 'Close', description: 'Close the studio without saving.', shortcut: 'Esc' }}>
          <span className="sr-only">Close</span>
        </Button>
      </header>

      <div className="grid min-h-0 flex-1 overflow-y-auto lg:grid-cols-[minmax(0,1fr)_21rem] lg:overflow-hidden">
        {/* Preview and templates */}
        <div className="min-w-0 space-y-4 p-5 lg:overflow-y-auto">
          <div ref={previewBox} className="w-full">
            <div className="relative mx-auto overflow-hidden rounded-lg shadow-lg ring-1 ring-line" style={{ width: w * scale, height: h * scale }}>
              <div style={{ transform: `scale(${scale})`, transformOrigin: 'top left', width: w, height: h }}>
                <CardCanvas template={template} data={data} look={look} fontsTick={fontsTick} onFit={setFits} cardRef={cardEl} />
              </div>
              {loading && (
                <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-pill bg-canvas/90 px-2 py-0.5 text-xs text-muted">
                  <LoaderCircle className="size-3 animate-spin" /> Loading picture…
                </span>
              )}
            </div>
            {!fits && (
              <p className="mt-2 text-center text-xs text-danger">
                The headline is too long for this layout at this size. Shorten it, or try a bigger size or another template.
              </p>
            )}
          </div>

          <div>
            <p className="mb-2 text-sm font-medium">Templates</p>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
              {TEMPLATES.map((t) => {
                const active = t.id === template.id
                return (
                  <Tip key={t.id} tip={{ title: t.name, description: `${t.hint}.${t.photo ? ' Best with a picture.' : ''}` }}>
                    <button
                      type="button"
                      onClick={() => setTemplateId(t.id)}
                      aria-pressed={active}
                      className={clsx('group w-full rounded-lg border-2 p-1 text-left transition-colors', active ? 'border-accent' : 'border-transparent hover:border-line')}
                    >
                      <span className="relative mx-auto block max-w-52 overflow-hidden rounded">
                        <Scaled w={w} h={h}>
                          <CardCanvas template={t} data={galleryData} look={{ ...look, font: '', border: '', accent: '' }} fontsTick={fontsTick} />
                        </Scaled>
                        {active && (
                          <span className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent">
                            <Check className="size-3" />
                          </span>
                        )}
                      </span>
                      <span className="mt-1 block truncate text-center text-xs font-medium">{t.name}</span>
                    </button>
                  </Tip>
                )
              })}
            </div>
            <p className="mt-2 text-[0.6875rem] text-faint">Templates show their own font, border and colour. Your changes on the right apply to the chosen one.</p>
          </div>
        </div>

        {/* Controls */}
        <div className="space-y-4 border-t border-line-soft p-5 lg:overflow-y-auto lg:border-l lg:border-t-0">
          <div>
            <p className="mb-1.5 text-[0.8125rem] font-medium text-muted">Size</p>
            <div className="grid grid-cols-3 gap-1.5" role="radiogroup" aria-label="Card size">
              {(Object.keys(SIZES) as CardSize[]).map((k) => (
                <Tip key={k} tip={{ title: `${SIZES[k].label} · ${SIZES[k].w} x ${SIZES[k].h}`, description: SIZES[k].hint }}>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={look.size === k}
                    onClick={() => setLookPart('size', k)}
                    className={clsx('w-full rounded-lg border px-2 py-1.5 text-xs font-medium', look.size === k ? 'border-accent bg-accent/10 text-ink' : 'border-line text-muted hover:text-ink')}
                  >
                    {SIZES[k].label}
                  </button>
                </Tip>
              ))}
            </div>
          </div>

          <div>
            <p className="mb-1.5 text-[0.8125rem] font-medium text-muted">Picture</p>
            <div className="grid grid-cols-4 gap-1.5">
              <PictureButton active={!photoUrl} onClick={() => setPhotoUrl(null)} label="No picture">
                <span className="grid size-full place-items-center bg-panel-2 text-faint">
                  <ImageOff className="size-4" />
                </span>
              </PictureButton>
              {choices.slice(0, 11).map((c) => (
                <PictureButton key={c.url} active={photoUrl === c.url} onClick={() => setPhotoUrl(c.url)} label={pictureLabel(c)}>
                  <SafeImg src={c.thumb ?? c.url} alt="" className="size-full object-cover" />
                  {!c.safe && !c.rights_confirmed && (
                    <span className="absolute left-0.5 top-0.5 grid size-4 place-items-center rounded-full bg-canvas/90 text-accent">
                      <ShieldAlert className="size-2.5" />
                    </span>
                  )}
                </PictureButton>
              ))}
            </div>
            <p className="mt-1.5 text-[0.6875rem] text-faint">
              {photoNeedsRights
                ? "This is another outlet's photo: the card keeps its credit, and rights must be confirmed before approving."
                : 'The pictures in this draft’s list. To use your own, close this, upload it under Images, then come back.'}
            </p>
          </div>

          <Field label="Headline">
            <Textarea value={headline} onChange={(e) => setHeadline(e.target.value)} rows={3} maxLength={300} className="text-sm" />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Label">
              <Input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={40} placeholder="e.g. Funding" className="h-9" />
            </Field>
            <Field label="Date">
              <Input value={date} onChange={(e) => setDate(e.target.value)} maxLength={40} placeholder="Leave empty to hide" className="h-9" />
            </Field>
          </div>
          <Field label="Organization">
            <Input value={org} onChange={(e) => setOrg(e.target.value)} maxLength={80} placeholder="Leave empty to hide" className="h-9" />
          </Field>
          {logoUrl && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-[0.8125rem] font-medium text-muted">Organization's logo</span>
              <Toggle checked={showLogo} onChange={setShowLogo} label="Show the organization's logo" tip={{ title: "Organization's logo", description: 'Show the logo next to its name (layouts that have a spot for it).' }} />
            </div>
          )}

          <div className="grid grid-cols-2 gap-2">
            <Field label="Headline font">
              <Select value={look.font} onChange={(e) => setLookPart('font', e.target.value)} className="h-9 text-sm">
                <option value="">Template's ({FONTS.find((f) => f.id === template.font)?.name})</option>
                {FONTS.map((f) => (
                  <option key={f.id} value={f.id}>{f.name}</option>
                ))}
              </Select>
            </Field>
            <Field label="Border">
              <Select value={look.border} onChange={(e) => setLookPart('border', e.target.value as BorderId | '')} className="h-9 text-sm">
                <option value="">Template's ({BORDERS.find((b) => b.id === template.border)?.name})</option>
                {BORDERS.map((b) => (
                  <option key={b.id} value={b.id}>{b.name}</option>
                ))}
              </Select>
            </Field>
          </div>

          <div>
            <p className="mb-1.5 text-[0.8125rem] font-medium text-muted">Accent colour</p>
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Accent colour">
              <Tip tip={{ title: "Template's colour", description: 'The colour this template was designed with.' }}>
                <button
                  type="button"
                  role="radio"
                  aria-checked={!look.accent}
                  onClick={() => setLookPart('accent', '')}
                  className={clsx('h-7 rounded-pill border px-2.5 text-[0.6875rem] font-medium', !look.accent ? 'border-accent bg-accent/10' : 'border-line text-muted')}
                >
                  Template's
                </button>
              </Tip>
              {ACCENTS.map((a) => (
                <Tip key={a.color} tip={{ title: a.name, description: 'Labels, lines and borders in this colour.' }}>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={look.accent === a.color}
                    aria-label={a.name}
                    onClick={() => setLookPart('accent', a.color)}
                    className={clsx('size-7 rounded-full ring-offset-2 ring-offset-panel', look.accent === a.color ? 'ring-2 ring-accent' : 'ring-1 ring-line')}
                    style={{ background: a.color }}
                  />
                </Tip>
              ))}
            </div>
          </div>
        </div>
      </div>

      <footer className="flex flex-col-reverse gap-2 border-t border-line-soft px-5 py-3 sm:flex-row sm:items-center sm:justify-end">
        <Button variant="ghost" onClick={onClose} disabled={busy} tip={{ title: 'Cancel', description: 'Close without saving a card.', shortcut: 'Esc' }}>
          Cancel
        </Button>
        <Button
          variant="outline"
          loading={download.isPending}
          disabled={busy || Boolean(notReady)}
          disabledReason={notReady}
          icon={<Download className="size-4" />}
          tip={{ title: 'Download the card', description: `Save it to your computer as a JPEG (${w} x ${h}), for social media. The draft is not changed.` }}
          onClick={() => download.mutate()}
        >
          Download
        </Button>
        <Button
          variant="primary"
          loading={use.isPending}
          disabled={busy || Boolean(notReady)}
          disabledReason={notReady}
          icon={<Check className="size-4" />}
          tip={{ title: 'Use this card', description: 'Save the card and make it the article image. It is added to the Images list, so you can switch back.' }}
          onClick={() => use.mutate()}
        >
          {use.isPending ? 'Saving the card…' : 'Use this card'}
        </Button>
      </footer>
    </div>
  )
}

function pictureLabel(c: ImageCandidate) {
  if (c.ai_generated) return 'AI picture'
  if (c.provider === 'source') return 'Story photo'
  if (c.provider === 'company') return 'Company photo'
  if (c.person) return c.person
  return c.credit || 'Picture'
}

function PictureButton({ active, onClick, label, children }: { active: boolean; onClick: () => void; label: string; children: ReactNode }) {
  return (
    <Tip tip={{ title: label, description: active ? 'On the card now.' : 'Put this on the card.' }}>
      <button
        type="button"
        onClick={onClick}
        aria-pressed={active}
        aria-label={label}
        className={clsx('relative aspect-square w-full overflow-hidden rounded-md border-2', active ? 'border-accent' : 'border-transparent hover:border-line')}
      >
        {children}
      </button>
    </Tip>
  )
}
