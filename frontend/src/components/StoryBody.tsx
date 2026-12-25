import { useMutation, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowDown, ArrowUp, Check, GripVertical, ImagePlus, LoaderCircle, Pencil, ShieldAlert, Trash2, Upload } from 'lucide-react'
import { Fragment, useEffect, useMemo, useRef, useState } from 'react'
import type { DragEvent } from 'react'
import Markdown from 'react-markdown'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { insertPictures, joinStory, movePicture, removePicture, samePicture, setCaption, splitStory } from '../lib/bodyImages'
import type { StoryBlock, StoryPicture } from '../lib/bodyImages'
import { prepareImage, toBase64 } from '../lib/files'
import { creditOf, DRAG_PICTURE, DRAG_PLACED, IMAGE_TYPES, kindOf, needsRights, ownerOf, shortCredit } from '../lib/pictures'
import type { ArticleDetail, ImageCandidate } from '../lib/types'
import { IconButton, Modal } from '../pages/workspace/shared'
import { Tip } from './Tooltip'
import { Button, Field, Input, SafeImg, Select } from './ui'

type Placed = Extract<StoryBlock, { kind: 'picture' }>

const asPicture = (c: ImageCandidate): StoryPicture => {
  const credit = creditOf(c) || ''
  return { url: c.url, alt: c.alt || c.person || '', caption: c.person && !credit.includes(c.person) ? `${c.person}. ${credit}` : credit }
}

/** The first words of a block, for the list of places. */
const opening = (b: StoryBlock) => {
  const text = b.kind === 'picture' ? `Picture: ${b.caption || b.alt || 'no caption'}` : b.text.replace(/\]\([^)]*\)/g, '').replace(/[#>*_[\]`]/g, '').replace(/\s+/g, ' ').trim()
  return text.length > 60 ? `${text.slice(0, 60)}…` : text
}

/** Which kind of drag this is, or null when it isn't for the story. Pictures dragged out of a web page also carry a
 *  file, but with an address too: those are left alone. */
const dragKind = (e: { dataTransfer: DataTransfer | null }): 'move' | 'pick' | 'files' | null => {
  const types = e.dataTransfer?.types ?? []
  if (types.includes(DRAG_PLACED)) return 'move'
  if (types.includes(DRAG_PICTURE)) return 'pick'
  return types.includes('Files') && !types.includes('text/uri-list') ? 'files' : null
}

/** The story as it reads, with places for pictures between its paragraphs: point between two and press +, or drop
 *  pictures there. Every change is saved at once and can be undone. */
export function StoryBody({ article, onUpdated, onConfirmRights }: {
  article: ArticleDetail
  onUpdated: (d: ArticleDetail) => void
  onConfirmRights: (c: ImageCandidate) => void
}) {
  const qc = useQueryClient()
  const key = ['article', article.id]
  const blocks = useMemo(() => splitStory(article.body_md), [article.body_md])
  const candidates = article.image_candidates ?? []
  const box = useRef<HTMLDivElement>(null)
  const [dropAt, setDropAt] = useState<number | null>(null)
  const [pickAt, setPickAt] = useState<number | null>(null)
  const [uploadingAt, setUploadingAt] = useState<number | null>(null)
  const [captionAt, setCaptionAt] = useState<number | null>(null)
  const latest = useRef(0)
  const focusNext = useRef<string | null>(null)

  const save = useMutation({
    scope: { id: `story-${article.id}` }, // one after the other, so the last change is the one that stays
    mutationFn: ({ body }: { body: string; n: number }) => api.updateArticle(article.id, { body_md: body }),
    onSuccess: (d, { n }) => {
      if (n === latest.current) onUpdated(d)
    },
    onError: (e: Error) => {
      void qc.invalidateQueries({ queryKey: key })
      toast.error("The story's pictures weren't saved", { description: `${e.message} The saved version is shown again.` })
    },
  })
  const current = () => qc.getQueryData<ArticleDetail>(key)?.body_md ?? article.body_md
  const apply = (change: (body: string) => string, done?: string) => {
    const before = current()
    const after = change(before)
    if (after === before) return
    void qc.cancelQueries({ queryKey: key })
    qc.setQueryData<ArticleDetail>(key, (a) => (a ? { ...a, body_md: after } : a))
    save.mutate({ body: after, n: ++latest.current })
    if (!done) return
    toast.success(done, {
      action: {
        label: 'Undo',
        onClick: () => {
          if (joinStory(splitStory(current())) === joinStory(splitStory(after))) apply(() => before)
          else toast.info('The story has changed since', { description: 'Use the buttons on the picture instead.' })
        },
      },
    })
  }
  const place = (at: number, pictures: StoryPicture[]) =>
    apply((b) => insertPictures(b, at, pictures), pictures.length === 1 ? 'Picture placed in the story' : `${pictures.length} pictures placed in the story`)

  /** Upload files into the article's list of pictures; what came through is returned. */
  const upload = async (files: File[], credit = ''): Promise<ImageCandidate[]> => {
    const added: ImageCandidate[] = []
    for (const f of files) {
      try {
        if (!IMAGE_TYPES.split(',').includes(f.type)) throw new Error('Choose a JPEG, PNG, WebP or GIF picture.')
        const up = await api.uploadImage(f.name, await toBase64(await prepareImage(f)))
        const d = await api.useUploadedImage(article.id, up.id, credit.trim() || undefined, false)
        qc.setQueryData<ArticleDetail>(key, (a) => (a ? { ...a, image_candidates: d.image_candidates } : a))
        const c = d.image_candidates?.find((x) => x.url.endsWith(up.id))
        if (c) added.push(c)
      } catch (e) {
        toast.error(`“${f.name}” wasn't uploaded`, { description: (e as Error).message })
      }
    }
    return added
  }
  const dropFiles = async (at: number, files: File[]) => {
    setUploadingAt(at)
    try {
      const added = await upload(files)
      if (added.length) place(at, added.map(asPicture))
    } finally {
      setUploadingAt(null)
    }
  }

  // A file dropped beside the story must not make the browser leave the page.
  useEffect(() => {
    const stop = (e: globalThis.DragEvent) => {
      if (e.defaultPrevented || dragKind(e) !== 'files') return
      e.preventDefault()
      if (e.type === 'dragover') e.dataTransfer!.dropEffect = 'none'
    }
    window.addEventListener('dragover', stop)
    window.addEventListener('drop', stop)
    return () => {
      window.removeEventListener('dragover', stop)
      window.removeEventListener('drop', stop)
    }
  }, [])

  // After a move, the same button keeps the focus so it can be pressed again.
  useEffect(() => {
    if (!focusNext.current) return
    const [url, label] = focusNext.current.split('\n')
    focusNext.current = null
    const fig = [...(box.current?.querySelectorAll<HTMLElement>('[data-picture]') ?? [])].find((f) => f.dataset.picture === url)
    fig?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    const button = (l: string) => fig?.querySelector<HTMLElement>(`button[aria-label="${l}"]:not(:disabled)`)
    // At the start or the end that button is off: the other one gets the focus.
    ;(button(label) ?? button(label === 'Move up' ? 'Move down' : 'Move up'))?.focus({ preventScroll: true })
  }, [article.body_md])

  const busy = uploadingAt !== null
  const gapAt = (y: number) => {
    const els = [...(box.current?.querySelectorAll<HTMLElement>(':scope > [data-block]') ?? [])]
    const i = els.findIndex((el) => {
      const r = el.getBoundingClientRect()
      return y < r.top + r.height / 2
    })
    return i < 0 ? els.length : i
  }
  const over = (e: DragEvent) => {
    const kind = dragKind(e)
    if (!kind || busy) return
    e.preventDefault()
    e.dataTransfer.dropEffect = kind === 'move' ? 'move' : 'copy'
    setDropAt(gapAt(e.clientY))
  }
  const drop = (e: DragEvent) => {
    const kind = dragKind(e)
    setDropAt(null)
    if (!kind || busy) return
    e.preventDefault()
    const at = gapAt(e.clientY)
    if (kind === 'move') {
      const from = Number(e.dataTransfer.getData(DRAG_PLACED))
      if (blocks[from]?.kind === 'picture') apply((b) => movePicture(b, from, at), 'Picture moved')
    } else if (kind === 'pick') {
      const c = candidates.find((x) => x.url === e.dataTransfer.getData(DRAG_PICTURE))
      if (c) place(at, [asPicture(c)])
    } else void dropFiles(at, [...e.dataTransfer.files])
  }

  const move = (i: number, dir: 'up' | 'down', url: string) => {
    focusNext.current = `${url}\n${dir === 'up' ? 'Move up' : 'Move down'}`
    apply((b) => movePicture(b, i, dir === 'up' ? i - 1 : i + 2))
  }

  const gap = (i: number) => (
    <div className="not-prose relative z-10 h-0 font-sans">
      <div className="group/gap absolute inset-x-0 -top-3 flex h-6 items-center justify-center">
        {dropAt === i && <span data-drop-line className="absolute inset-x-0 h-1 rounded-full bg-accent" />}
        {uploadingAt === i ? (
          <span role="status" className="relative inline-flex items-center gap-1.5 rounded-full border border-line bg-panel px-2.5 py-0.5 text-xs text-muted shadow-sm">
            <LoaderCircle className="size-3.5 animate-spin" /> Uploading…
          </span>
        ) : (
          dropAt === null && !busy && (
            <button
              type="button"
              onClick={() => setPickAt(i)}
              aria-label={i === 0 ? 'Add pictures at the start' : i === blocks.length ? 'Add pictures at the end' : `Add pictures after part ${i}`}
              className="inline-flex items-center gap-1 rounded-full border border-line bg-panel px-2.5 py-0.5 text-xs text-muted opacity-0 shadow-sm transition-opacity hover:text-ink focus-visible:opacity-100 group-hover/gap:opacity-100 [@media(hover:none)]:opacity-90"
            >
              <ImagePlus className="size-3.5" /> Picture
            </button>
          )
        )}
      </div>
    </div>
  )

  const seen = new Map<string, number>()
  const keyOf = (b: StoryBlock) => {
    const base = b.kind === 'picture' ? `p:${b.url}` : `t:${b.text}`
    const n = seen.get(base) ?? 0
    seen.set(base, n + 1)
    return `${base}#${n}`
  }
  const editingPicture = captionAt !== null ? blocks[captionAt] : undefined

  return (
    <>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1">
        <Button
          size="sm"
          variant="outline"
          icon={<ImagePlus className="size-4" />}
          disabled={busy}
          disabledReason="Wait for the upload to finish."
          tip={{ title: 'Add pictures to the story', description: "Choose one or more of the article's pictures, or upload your own, and where they go." }}
          onClick={() => setPickAt(Math.min(1, blocks.length))}
        >
          Add pictures to the story
        </Button>
        <span className="text-xs text-faint">
          <span className="[@media(hover:none)]:hidden">Or drag one from the Images list, or from your computer, to its place in the text.</span>
          <span className="hidden [@media(hover:none)]:inline">Or tap a “Picture” button in the text.</span>
        </span>
      </div>
      <div
        ref={box}
        data-story
        onDragOver={over}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropAt(null)
        }}
        onDrop={drop}
        className="prose dark:prose-invert mt-4 max-w-none font-serif text-[1.125rem] leading-[1.75] prose-p:text-ink/90 prose-headings:font-display prose-headings:tracking-tight prose-a:text-accent prose-strong:text-ink prose-blockquote:border-accent/60"
      >
        {blocks.map((b, i) => (
          <Fragment key={keyOf(b)}>
            {gap(i)}
            <div data-block>
              {b.kind === 'text' ? (
                <Markdown>{b.text}</Markdown>
              ) : (
                <PlacedPicture
                  picture={b}
                  candidate={candidates.find((c) => samePicture(c.url, b.url))}
                  index={i}
                  last={i === blocks.length - 1}
                  busy={busy}
                  onMove={(dir) => move(i, dir, b.url)}
                  onCaption={() => setCaptionAt(i)}
                  onRemove={() => apply((s) => removePicture(s, i), 'Picture taken out of the story')}
                  onConfirmRights={onConfirmRights}
                  onDragEnd={() => setDropAt(null)}
                />
              )}
            </div>
          </Fragment>
        ))}
        {gap(blocks.length)}
      </div>

      <Modal open={pickAt !== null} title="Add pictures to the story" onClose={() => setPickAt(null)} wide>
        {pickAt !== null && (
          <PicturePicker
            candidates={candidates}
            blocks={blocks}
            at={pickAt}
            onUpload={upload}
            onAdd={(at, chosen) => {
              setPickAt(null)
              place(at, chosen.map(asPicture))
            }}
          />
        )}
      </Modal>
      <Modal open={editingPicture?.kind === 'picture'} title="Caption and credit" onClose={() => setCaptionAt(null)}>
        {editingPicture?.kind === 'picture' && (
          <CaptionForm
            picture={editingPicture}
            candidate={candidates.find((c) => samePicture(c.url, editingPicture.url))}
            onSave={(caption) => {
              const i = captionAt!
              setCaptionAt(null)
              apply((s) => setCaption(s, i, caption), 'Caption saved')
            }}
          />
        )}
      </Modal>
    </>
  )
}

function PlacedPicture({ picture, candidate: c, index, last, busy, onMove, onCaption, onRemove, onConfirmRights, onDragEnd }: {
  picture: Placed
  candidate?: ImageCandidate
  index: number
  last: boolean
  busy: boolean
  onMove: (dir: 'up' | 'down') => void
  onCaption: () => void
  onRemove: () => void
  onConfirmRights: (c: ImageCandidate) => void
  onDragEnd: () => void
}) {
  const wait = busy ? 'Wait for the upload to finish.' : undefined
  return (
    <figure data-picture={picture.url} className="not-prose my-8 overflow-hidden rounded-xl border border-line-soft bg-panel/50 font-sans">
      <div
        draggable={!busy}
        onDragStart={(e) => {
          e.dataTransfer.setData(DRAG_PLACED, String(index))
          e.dataTransfer.effectAllowed = 'move'
        }}
        onDragEnd={onDragEnd}
        className="relative cursor-grab active:cursor-grabbing"
      >
        <SafeImg src={picture.url} alt={picture.alt} draggable={false} className="mx-auto block max-h-[32rem] min-h-24 w-full object-contain" />
        <span className="absolute left-2 top-2 grid size-7 place-items-center rounded-md bg-canvas/90 text-muted shadow-sm [@media(hover:none)]:hidden" aria-hidden>
          <GripVertical className="size-4" />
        </span>
        {c && needsRights(c) && (
          <span className="absolute right-2 top-2 inline-flex items-center gap-1 rounded-full bg-canvas/90 px-2.5 py-1 font-mono text-[0.625rem] uppercase tracking-wide text-accent shadow-sm">
            <ShieldAlert className="size-3.5" /> Rights not confirmed
          </span>
        )}
      </div>
      <figcaption className="flex items-start justify-between gap-3 border-t border-line-soft px-3 py-2">
        <span className="min-w-0 break-words pt-1 text-xs leading-snug text-muted">{picture.caption || <em className="text-faint">No caption or credit</em>}</span>
        <span className="flex shrink-0">
          <IconButton label="Move up" desc="One paragraph higher" onClick={() => onMove('up')} disabled={busy || index === 0} disabledReason={wait ?? 'It is already at the start.'}>
            <ArrowUp className="size-4" />
          </IconButton>
          <IconButton label="Move down" desc="One paragraph lower" onClick={() => onMove('down')} disabled={busy || last} disabledReason={wait ?? 'It is already at the end.'}>
            <ArrowDown className="size-4" />
          </IconButton>
          <IconButton label="Edit caption" onClick={onCaption} disabled={busy} disabledReason={wait}>
            <Pencil className="size-4" />
          </IconButton>
          <IconButton label="Take out of the story" desc="It stays in the Images list." onClick={onRemove} disabled={busy} disabledReason={wait} danger>
            <Trash2 className="size-4" />
          </IconButton>
        </span>
      </figcaption>
      {c && needsRights(c) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-soft bg-accent/10 px-3 py-2">
          <p className="min-w-0 text-xs text-muted">
            {c.ai_edited ? `Based on a photo by ${ownerOf(c)}.` : `This photo belongs to ${ownerOf(c)}.`} May we publish it?
          </p>
          <Button size="sm" onClick={() => onConfirmRights(c)} tip={{ title: 'Confirm rights', description: 'Record that Potomac24 may publish this image. Your name is saved with it.' }}>
            We have rights
          </Button>
        </div>
      )}
    </figure>
  )
}

function CaptionForm({ picture, candidate, onSave }: { picture: Placed; candidate?: ImageCandidate; onSave: (caption: string) => void }) {
  const [text, setText] = useState(picture.caption)
  const credit = candidate ? creditOf(candidate) : ''
  const missing = Boolean(credit) && !text.toLowerCase().includes(credit.toLowerCase())
  return (
    <form
      className="space-y-4 p-5"
      onSubmit={(e) => {
        e.preventDefault()
        onSave(text.trim())
      }}
    >
      <Field label="Shown under the picture" hint="What it shows, then who took it.">
        <Input value={text} onChange={(e) => setText(e.target.value)} maxLength={400} autoFocus placeholder="e.g. The new lab in Baltimore. Photo: TEDCO" />
      </Field>
      {missing && (
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-accent">
          The credit “{credit}” is missing.
          <button type="button" className="underline" onClick={() => setText(`${text.trim().replace(/([^.!?])$/, '$1.')} ${credit}`.trim())}>
            Add it back
          </button>
        </p>
      )}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" tip={{ title: 'Save the caption' }}>Save caption</Button>
      </div>
    </form>
  )
}

/** Choose any number of the article's pictures (they are placed in the order chosen), upload more, and say where. */
function PicturePicker({ candidates, blocks, at, onUpload, onAdd }: {
  candidates: ImageCandidate[]
  blocks: StoryBlock[]
  at: number
  onUpload: (files: File[], credit: string) => Promise<ImageCandidate[]>
  onAdd: (at: number, chosen: ImageCandidate[]) => void
}) {
  const [chosen, setChosen] = useState<string[]>([])
  const [place, setPlace] = useState(at)
  const [credit, setCredit] = useState('')
  const [showStock, setShowStock] = useState(false)
  const [uploading, setUploading] = useState(0)
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const inStory = (c: ImageCandidate) => blocks.some((b) => b.kind === 'picture' && samePicture(b.url, c.url))
  const stock = candidates.filter((c) => c.stock)
  const shown = showStock ? candidates : candidates.filter((c) => !c.stock || chosen.includes(c.url))
  const toggle = (url: string) => setChosen((s) => (s.includes(url) ? s.filter((u) => u !== url) : [...s, url]))
  const add = async (files: File[]) => {
    if (!files.length || uploading) return
    setUploading(files.length)
    const added = await onUpload(files, credit)
    setUploading(0)
    setChosen((s) => [...s, ...added.map((c) => c.url)])
  }
  const picks = chosen.flatMap((u) => candidates.find((c) => c.url === u) ?? [])
  return (
    <div>
      <div className="space-y-4 p-5">
        <div
          onDragOver={(e) => {
            if (dragKind(e) !== 'files') return
            e.preventDefault()
            setOver(true)
          }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => {
            setOver(false)
            if (dragKind(e) !== 'files') return
            e.preventDefault()
            void add([...e.dataTransfer.files])
          }}
          className={clsx('rounded-xl border border-dashed p-3 transition-colors', over ? 'border-accent bg-accent/10' : 'border-line')}
        >
          <p className="text-sm font-medium">Upload your own</p>
          <p className="mt-0.5 text-xs text-muted">One or several pictures. Fill in the credit first; it goes on all of them.</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <Input value={credit} onChange={(e) => setCredit(e.target.value)} placeholder="Credit, e.g. Photo: TEDCO" aria-label="Credit for the uploaded pictures" maxLength={300} className="h-9 min-w-0 flex-1 basis-48" />
            <input
              ref={input}
              type="file"
              multiple
              accept={IMAGE_TYPES}
              className="hidden"
              onChange={(e) => {
                const files = [...(e.target.files ?? [])]
                e.target.value = ''
                void add(files)
              }}
            />
            <Button size="sm" className="h-9" loading={uploading > 0} icon={<Upload className="size-4" />} onClick={() => input.current?.click()} tip={{ title: 'Choose pictures', description: 'JPEG, PNG, WebP or GIF. Large phone photos are shrunk first.' }}>
              {uploading ? `Uploading ${uploading}…` : 'Choose files'}
            </Button>
          </div>
        </div>

        {shown.length > 0 ? (
          <div>
            <p className="text-sm font-medium">This article's pictures</p>
            <p className="mt-0.5 text-xs text-muted">Click all the ones you want. They are placed in the order you click them.</p>
            <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
              {shown.map((c) => {
                const n = chosen.indexOf(c.url) + 1
                return (
                  <Tip key={c.url} tip={{ title: creditOf(c) || 'Picture', description: [c.alt, needsRights(c) ? `${ownerOf(c)}'s photo: confirm rights before approving.` : null].filter(Boolean).join(' · ') || undefined }}>
                    <button
                      type="button"
                      aria-pressed={n > 0}
                      aria-label={`Choose picture: ${creditOf(c)}`}
                      onClick={() => toggle(c.url)}
                      className={clsx('relative aspect-[4/3] overflow-hidden rounded-lg border-2', n ? 'border-accent ring-2 ring-accent/30' : 'border-transparent hover:border-line')}
                    >
                      <SafeImg src={c.thumb ?? c.url} alt={c.alt ?? ''} className="size-full object-cover" />
                      <span className="absolute left-1 top-1 flex items-center gap-1">
                        <span className="rounded bg-canvas/90 px-1.5 py-px font-mono text-[0.5625rem] uppercase tracking-wide text-ink">{kindOf(c)}</span>
                        {needsRights(c) && (
                          <span className="grid size-4 place-items-center rounded-full bg-canvas/90 text-accent">
                            <ShieldAlert className="size-2.5" />
                          </span>
                        )}
                      </span>
                      {n > 0 ? (
                        <span className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-xs font-semibold text-on-accent">{n}</span>
                      ) : (
                        inStory(c) && <InStoryBadge className="absolute bottom-6 right-1" />
                      )}
                      <span className="absolute inset-x-0 bottom-0 truncate bg-canvas/85 px-1 py-0.5 text-center font-mono text-[0.5625rem] text-muted">{shortCredit(c)}</span>
                    </button>
                  </Tip>
                )
              })}
            </div>
          </div>
        ) : (
          <p className="text-sm text-muted">This article has no pictures yet. Upload one here, or search for one in the Images panel.</p>
        )}
        {stock.length > 0 && (
          <button type="button" className="text-xs text-muted hover:text-ink" onClick={() => setShowStock((v) => !v)} aria-expanded={showStock}>
            {showStock ? 'Hide' : 'Show'} {stock.length} stock photo{stock.length === 1 ? '' : 's'} (not of this story)
          </button>
        )}
      </div>
      <div className="sticky bottom-0 z-10 flex flex-wrap items-end justify-between gap-3 border-t border-line-soft bg-panel px-5 py-3">
        <label className="min-w-0 flex-1 basis-60 text-xs text-muted">
          Where in the story
          <Select value={place} onChange={(e) => setPlace(Number(e.target.value))} className="mt-1 h-9 w-full text-sm">
            <option value={0}>At the start</option>
            {blocks.map((b, i) => (
              <option key={i} value={i + 1}>{i === blocks.length - 1 ? 'At the end, after' : 'After'}: {opening(b)}</option>
            ))}
          </Select>
        </label>
        <Button
          variant="primary"
          disabled={!picks.length || uploading > 0}
          disabledReason={uploading ? 'Wait for the upload to finish.' : 'Choose or upload a picture first.'}
          tip={{ title: 'Place in the story', description: 'You can move them afterwards.' }}
          onClick={() => onAdd(place, picks)}
        >
          {picks.length > 1 ? `Add ${picks.length} pictures` : 'Add picture'}
        </Button>
      </div>
    </div>
  )
}

export function InStoryBadge({ className }: { className?: string }) {
  return (
    <span className={clsx('inline-flex items-center gap-0.5 rounded-full bg-canvas/90 px-1.5 py-px font-mono text-[0.5625rem] uppercase text-success', className)}>
      <Check className="size-2.5" /> In story
    </span>
  )
}
