import { useQuery, keepPreviousData } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Check, ChevronDown, Code2, Download, HelpCircle, ImagePlus, Sparkles, Trash2, Undo2, Upload, Wand2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { Button, Card, BlockHeading, Field, ImageTextOption, imageTextMissing, imageTextToSend, Input, Select, Skeleton, Textarea, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { prepareImage, toBase64 } from '../lib/files'
import { saveBlob, useDebounced } from '../lib/magazine'
import type { IssueSettings } from '../lib/magazine'
import type { CoverStyle, MagazineOptions, MagazinePost } from '../lib/types'

const AI_EXAMPLES = [
  'Make the background navy and the title red',
  'Put the photo in a circle on the right',
  'Add a "Special Funding Issue" banner across the top',
  'Use a huge faded "24" behind the title',
  'Make it look like a premium business magazine',
]

type Snapshot = Pick<IssueSettings, 'cover_style' | 'cover_html' | 'title' | 'subtitle' | 'cover_kicker' | 'cover_color'>

/** A cover page (794 × 1123 px = A4 at 96 dpi) shrunk to fit its box. */
function CoverThumb({ html, title }: { html: string; title: string }) {
  const box = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(0.15)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setScale(entry.contentRect.width / 794))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return (
    <div ref={box} className="relative aspect-[210/297] w-full overflow-hidden bg-white">
      <iframe
        title={title}
        srcDoc={html}
        sandbox=""
        tabIndex={-1}
        aria-hidden
        className="pointer-events-none absolute left-0 top-0 h-[1123px] w-[794px] origin-top-left border-0"
        style={{ transform: `scale(${scale})` }}
      />
    </div>
  )
}

function Tile({ selected, label, onClick, children }: { selected: boolean; label: string; onClick: () => void; children: ReactNode }) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onClick}
      className={clsx(
        'group relative overflow-hidden rounded-lg border text-left transition-all',
        selected ? 'border-accent ring-2 ring-accent/40' : 'border-line hover:border-faint',
      )}
    >
      {children}
      <span className={clsx('block truncate px-1.5 py-1 text-[0.6875rem]', selected ? 'font-medium text-accent' : 'text-muted group-hover:text-ink')}>{label}</span>
      {selected && (
        <span className="absolute right-1 top-1 grid size-4 place-items-center rounded-full bg-accent text-on-accent">
          <Check className="size-3" />
        </span>
      )}
    </button>
  )
}

export function MagazineCover({
  settings,
  set,
  body,
  picked,
}: {
  settings: IssueSettings
  set: (patch: Partial<IssueSettings>) => void
  body: MagazineOptions
  picked: MagazinePost[]
}) {
  const confirm = useConfirm()
  const [help, setHelp] = useState(false)
  const [showHtml, setShowHtml] = useState(false)
  const [instruction, setInstruction] = useState('')
  const [aiBusy, setAiBusy] = useState(false)
  const [aiResult, setAiResult] = useState<{ summary: string; before: Snapshot } | null>(null)
  const [uploading, setUploading] = useState(false)
  const [photoPrompt, setPhotoPrompt] = useState('')
  const [photoBusy, setPhotoBusy] = useState(false)
  const [photoText, setPhotoText] = useState<string | null>(null)
  // Whether the image in the upload slot was made by AI (labels only; the slot holds one image either way).
  const [aiPhotoId, setAiPhotoId] = useState<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)

  // The gallery only depends on what a cover shows, not on layout or the editor's note.
  const galleryKey = useDebounced(
    JSON.stringify({
      ...body,
      intro: '',
      layout: 'single',
      group_by_section: false,
      full_text: false,
      post_ids: body.post_ids,
    }),
    800,
  )
  const gallery = useQuery({
    queryKey: ['magazine-covers', galleryKey],
    queryFn: () => api.magazineCovers(JSON.parse(galleryKey) as MagazineOptions),
    enabled: body.post_ids.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    retry: 1,
  })

  const style = settings.cover_style
  const hasUpload = Boolean(settings.cover_upload_id)
  const pick = (cover_style: CoverStyle) => set({ cover_style })
  const currentSource = () =>
    style === 'custom' && settings.cover_html.trim()
      ? settings.cover_html
      : gallery.data?.designs.find((d) => d.id === style)?.source ?? gallery.data?.designs[0]?.source ?? ''

  const editHtml = async () => {
    if (style !== 'custom') {
      if (settings.cover_html.trim()) {
        const ok = await confirm({
          title: 'Replace your HTML cover?',
          body: <p>You already have your own HTML cover. Editing this design copies its HTML over yours.</p>,
          confirmLabel: 'Replace it',
          tone: 'danger',
          alternative: { label: 'Edit mine instead', onSelect: () => { set({ cover_style: 'custom' }); setShowHtml(true) } },
        })
        if (!ok) return
      }
      const source = currentSource()
      if (!source) {
        toast.error('The designs are still loading. Try again in a moment.')
        return
      }
      set({ cover_style: 'custom', cover_html: source })
    }
    setShowHtml(true)
  }

  const applyAI = async () => {
    const text = instruction.trim()
    if (text.length < 3) return
    const before: Snapshot = {
      cover_style: settings.cover_style,
      cover_html: settings.cover_html,
      title: settings.title,
      subtitle: settings.subtitle,
      cover_kicker: settings.cover_kicker,
      cover_color: settings.cover_color,
    }
    setAiBusy(true)
    try {
      // An uploaded whole-page image can't be restyled: the AI starts from the default design instead.
      const res = await api.magazineCoverAI({ ...body, cover_style: style === 'upload' ? 'classic' : style }, text)
      set({
        cover_style: 'custom',
        cover_html: res.html,
        ...(res.fields.title ? { title: res.fields.title } : {}),
        ...(res.fields.subtitle !== undefined ? { subtitle: res.fields.subtitle } : {}),
        ...(res.fields.kicker !== undefined ? { cover_kicker: res.fields.kicker } : {}),
        ...(res.fields.color ? { cover_color: res.fields.color } : {}),
      })
      setAiResult({ summary: res.summary, before })
      setInstruction('')
      toast.success('Cover updated', { description: 'Check the preview. Not happy? Press Undo.' })
    } catch (e) {
      toast.error("The cover wasn't changed", { description: (e as Error).message })
    } finally {
      setAiBusy(false)
    }
  }

  const undoAI = () => {
    if (!aiResult) return
    set(aiResult.before)
    setAiResult(null)
    toast.success('Cover change undone')
  }

  const onFile = async (file: File) => {
    const isHtml = /\.html?$/i.test(file.name) || file.type === 'text/html'
    setUploading(true)
    try {
      if (isHtml) {
        if (file.size > 200_000) throw new Error('That HTML file is too large (200 KB at most).')
        const { html } = await api.magazineCleanCover(await file.text())
        set({ cover_style: 'custom', cover_html: html })
        setShowHtml(true)
        toast.success('HTML cover added', { description: 'Scripts and frames are removed. Use {{title}}, {{photo}}… to keep it live.' })
      } else {
        if (!file.type.startsWith('image/')) throw new Error('Choose a JPEG, PNG or WebP image, or an .html file.')
        const blob = await prepareImage(file)
        const up = await api.uploadImage(file.name, await toBase64(blob))
        set({ cover_upload_id: up.id, cover_upload_role: 'page', cover_style: 'upload' })
        toast.success('Cover image uploaded', { description: 'It now fills the whole cover. You can use it as the photo inside a design instead.' })
      }
    } catch (e) {
      toast.error("The cover wasn't uploaded", { description: (e as Error).message })
    } finally {
      setUploading(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }

  const makeAiPhoto = async () => {
    if (hasUpload && settings.cover_upload_id !== aiPhotoId) {
      const ok = await confirm({
        title: 'Replace your uploaded image?',
        body: <p>The cover holds one image of your own. The AI photo takes the place of the one you uploaded (you can upload it again later).</p>,
        confirmLabel: 'Make the AI photo',
      })
      if (!ok) return
    }
    setPhotoBusy(true)
    try {
      const res = await api.magazineCoverPhotoAI({ ...body, cover_upload_id: null }, photoPrompt.trim(), imageTextToSend(photoText))
      setAiPhotoId(res.id)
      set({ cover_upload_id: res.id, cover_upload_role: 'photo', ...(style === 'upload' ? { cover_style: 'classic' as const } : {}) })
      if (!photoPrompt.trim()) setPhotoPrompt(res.description)
      toast.success('AI cover photo ready', {
        description: photoPrompt.trim() ? 'It is now the cover photo. Not right? Change the description and make another.' : 'Pictured from the issue title and lead stories. Edit the description and make another if you like.',
      })
    } catch (e) {
      toast.error("The AI cover photo wasn't made", { description: (e as Error).message })
    } finally {
      setPhotoBusy(false)
    }
  }

  const removeUpload = async () => {
    const ok = await confirm({
      title: 'Remove the uploaded image?',
      body: <p>The cover goes back to the Potomac24 Classic design. You can upload the image again at any time.</p>,
      confirmLabel: 'Remove',
      tone: 'danger',
    })
    if (!ok) return
    set({ cover_upload_id: null, cover_upload_role: 'page', ...(style === 'upload' ? { cover_style: 'classic' as const } : {}) })
  }

  const downloadTemplate = () => {
    const source = currentSource()
    if (!source) return
    const doc = `<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>Potomac24 cover template</title>\n<style>body{margin:0}.cv{position:relative;width:210mm;height:297mm;overflow:hidden}</style></head>\n<body>\n<!-- Potomac24 magazine cover template. Edit freely, keep the {{placeholders}} (they are filled with the issue's\n     title, photos and headlines), then upload this file in Magazine setup > Cover > Upload. -->\n${source}\n</body></html>\n`
    saveBlob(new Blob([doc], { type: 'text/html;charset=utf-8' }), `potomac24-cover-${style === 'custom' ? 'custom' : style}.html`)
  }

  const withPhotos = picked.filter((p) => p.image)
  const photoFromUpload = hasUpload && settings.cover_upload_role === 'photo' && style !== 'upload'
  const designs = gallery.data?.designs

  return (
    <Card className="space-y-4 p-5">
      <div className="flex items-center justify-between gap-2">
        <BlockHeading>Cover</BlockHeading>
        <Button size="sm" variant="ghost" icon={<HelpCircle className="size-3.5" />} onClick={() => setHelp((h) => !h)} aria-expanded={help}>
          How to change it
        </Button>
      </div>

      {help && (
        <div className="space-y-2 rounded-xl border border-line-soft bg-panel-2 p-3 text-[0.8125rem] leading-relaxed text-muted">
          <p><b className="text-ink">1. Pick a design.</b> Potomac24 Classic is the default. Every design uses your title, subtitle, date, photo and lead headlines, so it updates as you edit.</p>
          <p><b className="text-ink">2. Adjust the text and colour</b> below: cover label, accent colour, cover photo and cover lines. No good photo? <i>Make the cover photo with AI</i> pictures one for you.</p>
          <p><b className="text-ink">3. Describe a change to the AI</b>, in plain words: “make the background navy and the title red”, “add a ‘Special Funding Issue’ banner”. It rewrites the design; Undo brings the old one back.</p>
          <p><b className="text-ink">4. Or bring your own design.</b> Upload an image (portrait A4, ideally 2480 × 3508 px, JPEG or PNG) to use as the whole cover or as its photo, or upload an .html file. Start from <i>Download template</i> to get one that keeps the {'{{title}}'}, {'{{photo}}'} and other placeholders live.</p>
          <p className="text-xs text-faint">The HTML, Print/PDF and PDF exports show the cover exactly as in the preview. Word gets a simpler branded cover with the same logo, photo and text (or your uploaded image).</p>
        </div>
      )}

      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Design</span>
        <div role="radiogroup" aria-label="Cover design" className="mt-1.5 grid grid-cols-3 gap-2">
          {designs
            ? designs.map((d) => (
                <Tile key={d.id} selected={style === d.id} label={d.name} onClick={() => pick(d.id)}>
                  <CoverThumb html={d.html} title={d.name} />
                </Tile>
              ))
            : Array.from({ length: 5 }, (_, i) => <Skeleton key={i} className="aspect-[210/297] w-full rounded-lg" />)}
          {settings.cover_html.trim() && (
            <Tile selected={style === 'custom'} label="Your HTML" onClick={() => pick('custom')}>
              {gallery.data?.custom ? (
                <CoverThumb html={gallery.data.custom} title="Your HTML cover" />
              ) : (
                <div className="grid aspect-[210/297] place-items-center bg-panel-2 text-faint"><Code2 className="size-5" /></div>
              )}
            </Tile>
          )}
          {hasUpload && settings.cover_upload_role === 'page' && (
            <Tile selected={style === 'upload'} label="Your image" onClick={() => pick('upload')}>
              {gallery.data?.upload ? (
                <CoverThumb html={gallery.data.upload} title="Your uploaded cover" />
              ) : (
                <div className="grid aspect-[210/297] place-items-center bg-panel-2 text-faint"><ImagePlus className="size-5" /></div>
              )}
            </Tile>
          )}
        </div>
        {gallery.isError && !gallery.data && (
          <p className="mt-2 text-xs text-danger">
            The designs couldn't be loaded: {(gallery.error as Error).message}{' '}
            <button type="button" className="underline" onClick={() => gallery.refetch()}>Try again</button>
          </p>
        )}
        {designs && style !== 'custom' && style !== 'upload' && (
          <p className="mt-1.5 text-xs text-faint">{designs.find((d) => d.id === style)?.description}</p>
        )}
      </div>

      {style !== 'upload' && (
        <>
          <Field label="Cover label" hint="Small label on the cover. Empty shows the month.">
            <Input value={settings.cover_kicker} maxLength={60} placeholder="e.g. Special edition" onChange={(e) => set({ cover_kicker: e.target.value })} />
          </Field>
          <div className="grid grid-cols-[1fr_auto] items-end gap-3">
            <Field label="Cover photo">
              <Select
                value={photoFromUpload ? 'upload' : settings.cover_post_id ?? ''}
                onChange={(e) => {
                  const v = e.target.value
                  if (v === 'upload') set({ cover_upload_role: 'photo' })
                  else set({ cover_post_id: v ? Number(v) : null, ...(photoFromUpload ? { cover_upload_role: 'page' as const } : {}) })
                }}
              >
                <option value="">First story with a photo</option>
                {withPhotos.map((p) => (
                  <option key={p.id} value={p.id}>{p.title.slice(0, 80)}</option>
                ))}
                {hasUpload && <option value="upload">{settings.cover_upload_id === aiPhotoId ? 'AI-made photo' : 'Your uploaded image'}</option>}
              </Select>
            </Field>
            <label className="block">
              <span className="text-[0.8125rem] font-medium text-muted">Accent</span>
              <span className="mt-1.5 flex h-10 items-center gap-1.5">
                <input
                  type="color"
                  aria-label="Accent colour"
                  value={settings.cover_color ?? '#e52521'}
                  onChange={(e) => set({ cover_color: e.target.value })}
                  className="h-9 w-10 cursor-pointer rounded-md border border-line bg-panel p-0.5"
                />
                {settings.cover_color && (
                  <button type="button" onClick={() => set({ cover_color: null })} className="text-xs text-faint underline hover:text-ink">
                    Reset
                  </button>
                )}
              </span>
            </label>
          </div>
          <div className="space-y-2 rounded-xl border border-line-soft p-3">
            <div className="flex items-center gap-2 text-sm font-medium">
              <Wand2 className="size-4 text-accent" /> Make the cover photo with AI
            </div>
            <Textarea
              rows={2}
              maxLength={600}
              value={photoPrompt}
              placeholder="Optional: what the photo should show, e.g. “Baltimore harbour at sunrise with modern offices”. Leave empty and the AI pictures the issue’s theme."
              onChange={(e) => setPhotoPrompt(e.target.value)}
            />
            <ImageTextOption
              value={photoText}
              onChange={setPhotoText}
              disabled={photoBusy}
              hint="Your title and cover lines are already printed by the design, so use this only for extra words in the photo."
            />
            <div className="flex items-center justify-between gap-2">
              <span className="text-[0.6875rem] text-faint">A new portrait picture, used as the cover photo in your design. Takes up to a minute.</span>
              <Button
                size="sm"
                variant="primary"
                icon={<Wand2 className="size-3.5" />}
                loading={photoBusy}
                disabled={body.post_ids.length === 0 || Boolean(imageTextMissing(photoText))}
                disabledReason={body.post_ids.length === 0 ? 'Pick at least one story first.' : imageTextMissing(photoText)}
                tip={{ title: 'Make an AI cover photo', description: 'A realistic editorial picture with no logos or real people, and no text unless you add some. Your title and cover lines sit on top of it.', effect: 'ai' }}
                onClick={() => void makeAiPhoto()}
              >
                {photoBusy ? 'Making…' : settings.cover_upload_id && settings.cover_upload_id === aiPhotoId ? 'Make another' : 'Make with AI'}
              </Button>
            </div>
          </div>
          <label className="flex items-center justify-between gap-3 text-sm">
            <span>
              Cover lines
              <span className="block text-xs text-faint">Up to four lead headlines on the cover.</span>
            </span>
            <Toggle checked={settings.cover_lines} onChange={(v) => set({ cover_lines: v })} label="Cover lines" />
          </label>
        </>
      )}

      <div className="space-y-2 rounded-xl border border-line-soft p-3">
        <div className="flex items-center gap-2 text-sm font-medium">
          <Sparkles className="size-4 text-accent" /> Change it with AI
        </div>
        <Textarea
          rows={2}
          maxLength={1500}
          value={instruction}
          placeholder="Describe the change, e.g. “make the background navy and put the photo in a circle”"
          onChange={(e) => setInstruction(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) void applyAI()
          }}
        />
        <div className="flex flex-wrap gap-1.5">
          {AI_EXAMPLES.map((ex) => (
            <button key={ex} type="button" onClick={() => setInstruction(ex)} className="rounded-pill border border-line px-2 py-0.5 text-[0.6875rem] text-muted hover:border-faint hover:text-ink">
              {ex}
            </button>
          ))}
        </div>
        <div className="flex items-center justify-between gap-2">
          <span className="text-[0.6875rem] text-faint">{style === 'upload' ? 'Starts from Potomac24 Classic (an uploaded image can’t be restyled).' : 'Starts from the design you have now. Ctrl+Enter to apply.'}</span>
          <Button
            size="sm"
            variant="primary"
            icon={<Sparkles className="size-3.5" />}
            loading={aiBusy}
            disabled={instruction.trim().length < 3}
            disabledReason={aiBusy ? undefined : 'Describe the change first (a few words is enough).'}
            onClick={() => void applyAI()}
          >
            Apply
          </Button>
        </div>
        {aiResult && (
          <div className="flex items-start justify-between gap-2 rounded-lg bg-accent/10 p-2 text-xs text-ink">
            <span>{aiResult.summary}</span>
            <Button size="sm" variant="ghost" icon={<Undo2 className="size-3.5" />} onClick={undoAI}>Undo</Button>
          </div>
        )}
      </div>

      <div className="space-y-2">
        <span className="text-[0.8125rem] font-medium text-muted">Your own design</span>
        <input
          ref={fileInput}
          type="file"
          accept="image/jpeg,image/png,image/webp,.html,.htm,text/html"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0]
            if (f) void onFile(f)
          }}
        />
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            icon={<Upload className="size-3.5" />}
            loading={uploading}
            onClick={() => fileInput.current?.click()}
            tip={{ title: 'Upload a cover', description: 'An image (JPEG, PNG or WebP; portrait A4, ideally 2480 × 3508 px) or an .html cover template.' }}
          >
            Upload image or HTML
          </Button>
          <Button size="sm" variant="ghost" icon={<Code2 className="size-3.5" />} onClick={() => void editHtml()} disabled={!designs} disabledReason="The designs are still loading.">
            Edit HTML
          </Button>
          <Button size="sm" variant="ghost" icon={<Download className="size-3.5" />} onClick={downloadTemplate} disabled={!designs} disabledReason="The designs are still loading." tip={{ title: 'Download template', description: 'The current design as an .html file, to edit in any editor and upload back.' }}>
            Template
          </Button>
        </div>

        {hasUpload && (
          <div className="space-y-2 rounded-lg border border-line-soft p-2.5">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-medium text-ink">{settings.cover_upload_id === aiPhotoId ? 'AI-made image' : 'Uploaded image'}</span>
              <button type="button" onClick={() => void removeUpload()} className="inline-flex items-center gap-1 text-faint hover:text-danger">
                <Trash2 className="size-3.5" /> Remove
              </button>
            </div>
            <div role="radiogroup" aria-label="Use the uploaded image as" className="grid grid-cols-2 gap-2">
              {([
                ['page', 'Whole cover', 'Your image is the cover.'],
                ['photo', 'Cover photo', 'Inside the chosen design.'],
              ] as const).map(([role, label, hint]) => {
                const on = role === 'page' ? style === 'upload' : photoFromUpload
                return (
                  <button
                    key={role}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() =>
                      role === 'page'
                        ? set({ cover_upload_role: 'page', cover_style: 'upload' })
                        : set({ cover_upload_role: 'photo', ...(style === 'upload' ? { cover_style: 'classic' as const } : {}) })
                    }
                    className={clsx('rounded-lg border px-2 py-1.5 text-left text-xs transition-colors', on ? 'border-accent/50 bg-accent/10 text-accent' : 'border-line text-muted hover:text-ink')}
                  >
                    <span className="block font-medium">{label}</span>
                    <span className="text-[0.6875rem] opacity-80">{hint}</span>
                  </button>
                )
              })}
            </div>
          </div>
        )}

        {style === 'custom' && (
          <div className="rounded-lg border border-line-soft">
            <button type="button" onClick={() => setShowHtml((s) => !s)} aria-expanded={showHtml} className="flex w-full items-center justify-between px-2.5 py-2 text-xs font-medium">
              Your HTML cover
              <ChevronDown className={clsx('size-3.5 transition-transform', showHtml && 'rotate-180')} />
            </button>
            {showHtml && (
              <div className="space-y-2 border-t border-line-soft p-2.5">
                <Textarea
                  rows={10}
                  spellCheck={false}
                  value={settings.cover_html}
                  maxLength={60_000}
                  onChange={(e) => set({ cover_html: e.target.value })}
                  className="font-mono text-[0.6875rem] leading-snug"
                />
                <details className="text-xs text-muted">
                  <summary className="cursor-pointer select-none text-ink">Placeholders you can use</summary>
                  <ul className="mt-1.5 space-y-0.5">
                    {Object.entries(gallery.data?.placeholders ?? {}).map(([k, v]) => (
                      <li key={k}>
                        <code className="font-mono text-accent">{`{{${k}}}`}</code> {v}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-1.5 text-faint">Keep the root as <code>&lt;div class="cv cv-mine"&gt;</code> and start every CSS rule with <code>.cv-mine</code>. Scripts, frames and remote stylesheets are removed.</p>
                </details>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  )
}
