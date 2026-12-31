import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowDown, ArrowLeft, ArrowUp, Code2, FileDown, FileText, GripVertical, LoaderCircle, Printer, RefreshCw, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button, Card, Empty, BlockHeading, Field, Input, SafeImg, Select, Textarea, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import { fileStem, saveBlob, storyDate, useDebounced } from '../lib/magazine'
import type { IssueSettings } from '../lib/magazine'
import type { MagazineFont, MagazineOptions, MagazinePost, MagazineTextSize, MagazineTheme, QrPosition } from '../lib/types'
import { MagazineCover } from './MagazineCover'

const DESIGN_THEMES: { id: MagazineTheme; label: string; hint: string; paper: string; accent: string }[] = [
  { id: 'classic', label: 'Classic', hint: 'Ivory pages, clay accent', paper: '#fbfaf7', accent: '#b24a26' },
  { id: 'leaf', label: 'Leaf', hint: 'Soft green pages, leaf accent', paper: '#f4f8ec', accent: '#3b7a4a' },
]
const DESIGN_FONTS: { id: MagazineFont; label: string; stack: string }[] = [
  { id: 'georgia', label: 'Georgia (serif)', stack: 'Georgia, serif' },
  { id: 'times', label: 'Times New Roman (serif)', stack: "'Times New Roman', serif" },
  { id: 'arial', label: 'Arial (sans-serif)', stack: 'Arial, sans-serif' },
  { id: 'verdana', label: 'Verdana (wide, easy to read)', stack: 'Verdana, sans-serif' },
]
const DESIGN_SIZES: { id: MagazineTextSize; label: string }[] = [
  { id: 'small', label: 'Small' },
  { id: 'medium', label: 'Medium' },
  { id: 'large', label: 'Large' },
]

/** Colours, typeface and text size of the magazine's inside pages (HTML, PDF and Word). */
function DesignSetup({ settings, set }: { settings: IssueSettings; set: (patch: Partial<IssueSettings>) => void }) {
  const font = DESIGN_FONTS.find((f) => f.id === settings.font_family) ?? DESIGN_FONTS[0]
  return (
    <Card className="space-y-4 p-5">
      <BlockHeading>Design</BlockHeading>
      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Theme</span>
        <div role="radiogroup" aria-label="Magazine theme" className="mt-1.5 grid grid-cols-2 gap-2">
          {DESIGN_THEMES.map((t) => (
            <button
              key={t.id}
              type="button"
              role="radio"
              aria-checked={settings.design_theme === t.id}
              onClick={() => set({ design_theme: t.id })}
              className={clsx(
                'flex items-center gap-2.5 rounded-lg border p-2 text-left transition-colors',
                settings.design_theme === t.id ? 'border-accent bg-accent/10' : 'border-line hover:border-faint',
              )}
            >
              <span aria-hidden className="relative h-10 w-8 shrink-0 rounded-sm border border-line" style={{ background: t.paper }}>
                <span className="absolute left-1 right-1 top-1.5 h-1 rounded-full" style={{ background: t.accent }} />
                <span className="absolute left-1 right-2 top-4 h-0.5 rounded-full bg-faint/60" />
                <span className="absolute left-1 right-1 top-5 h-0.5 rounded-full bg-faint/60" />
              </span>
              <span className="min-w-0">
                <span className={clsx('block text-sm', settings.design_theme === t.id ? 'font-medium text-accent' : 'text-ink')}>{t.label}</span>
                <span className="block text-xs text-faint">{t.hint}</span>
              </span>
            </button>
          ))}
        </div>
        <p className="mt-1 text-xs text-faint">Applies to the contents and story pages. The cover keeps its own design and colour.</p>
      </div>
      <Field label="Font" hint="Used for the stories and headings. Word uses the font if it is installed on the reader’s computer.">
        <Select value={settings.font_family} onChange={(e) => set({ font_family: e.target.value as MagazineFont })} style={{ fontFamily: font.stack }}>
          {DESIGN_FONTS.map((f) => (
            <option key={f.id} value={f.id} style={{ fontFamily: f.stack }}>
              {f.label}
            </option>
          ))}
        </Select>
      </Field>
      <div>
        <span className="text-[0.8125rem] font-medium text-muted">Text size</span>
        <div role="radiogroup" aria-label="Magazine text size" className="mt-1.5 grid grid-cols-3 gap-2">
          {DESIGN_SIZES.map((s) => (
            <button
              key={s.id}
              type="button"
              role="radio"
              aria-checked={settings.text_size === s.id}
              onClick={() => set({ text_size: s.id })}
              className={clsx(
                'h-9 rounded-lg border text-sm transition-colors',
                settings.text_size === s.id ? 'border-accent bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:text-ink',
              )}
            >
              {s.label}
            </button>
          ))}
        </div>
      </div>
    </Card>
  )
}

const QR_OPTIONS: { id: QrPosition; label: string; hint: string }[] = [
  { id: 'top-right', label: 'Top right', hint: 'Beside the first lines of the story' },
  { id: 'bottom-right', label: 'Bottom right', hint: 'Beside the last paragraph' },
]

/** QR code of each story's web address: on or off, and top or bottom right of the story text. */
function QrSetup({ settings, set }: { settings: IssueSettings; set: (patch: Partial<IssueSettings>) => void }) {
  const on = settings.qr_code
  return (
    <Card className="space-y-4 p-5">
      <BlockHeading>QR code</BlockHeading>
      <label className="flex items-center justify-between gap-3 text-sm">
        <span>
          QR code in every story
          <span className="block text-xs text-faint">Small, set into the text. Scanning it opens the story on potomac24.com.</span>
        </span>
        <Toggle checked={on} onChange={(v) => set({ qr_code: v })} label="QR code in every story" />
      </label>
      <div className={clsx('transition-opacity', !on && 'opacity-50')}>
        <span className="text-[0.8125rem] font-medium text-muted">Position</span>
        <div role="radiogroup" aria-label="QR code position" className="mt-1.5 grid grid-cols-2 gap-2">
          {QR_OPTIONS.map((o) => {
            const selected = settings.qr_position === o.id
            return (
              <button
                key={o.id}
                type="button"
                role="radio"
                aria-checked={selected}
                disabled={!on}
                onClick={() => set({ qr_position: o.id })}
                className={clsx(
                  'flex items-center gap-2.5 rounded-lg border p-2 text-left transition-colors disabled:cursor-not-allowed',
                  selected ? 'border-accent bg-accent/10' : 'border-line enabled:hover:border-faint',
                )}
              >
                <span aria-hidden className="relative h-11 w-8 shrink-0 rounded-sm border border-line bg-panel">
                  <span className="absolute left-1 top-1.5 h-0.5 w-3 rounded-full bg-faint/60" />
                  <span className="absolute left-1 top-3 h-0.5 w-3 rounded-full bg-faint/60" />
                  <span className="absolute left-1 top-[1.15rem] h-0.5 w-3 rounded-full bg-faint/60" />
                  <span className="absolute left-1 top-[1.65rem] h-0.5 w-3 rounded-full bg-faint/60" />
                  <span className={clsx('absolute right-1 size-2.5 rounded-[2px]', o.id === 'top-right' ? 'top-1' : 'bottom-1', selected ? 'bg-accent' : 'bg-ink/70')} />
                </span>
                <span className="min-w-0">
                  <span className={clsx('block text-sm', selected ? 'font-medium text-accent' : 'text-ink')}>{o.label}</span>
                  <span className="block text-xs text-faint">{o.hint}</span>
                </span>
              </button>
            )
          })}
        </div>
        <p className="mt-1.5 text-xs text-faint">
          {on ? 'The story text wraps around it, like the large first letter. Not on the cover.' : 'Turn the QR code on to choose where it goes.'}
        </p>
      </div>
    </Card>
  )
}

type Busy = null | 'html' | 'pdf' | 'docx' | 'print'

export function MagazineBuilder({
  picked,
  setPicked,
  settings,
  setSettings,
  onBack,
}: {
  picked: MagazinePost[]
  setPicked: (fn: (list: MagazinePost[]) => MagazinePost[]) => void
  settings: IssueSettings
  setSettings: (fn: (s: IssueSettings) => IssueSettings) => void
  onBack: () => void
}) {
  const [busy, setBusy] = useState<Busy>(null)
  const [dragFrom, setDragFrom] = useState<number | null>(null)
  const set = (patch: Partial<IssueSettings>) => setSettings((s) => ({ ...s, ...patch }))

  const body: MagazineOptions = { ...settings, issue_date: settings.issue_date || null, post_ids: picked.map((p) => p.id) }
  const key = JSON.stringify(body)
  const previewKey = useDebounced(key, 700)
  const preview = useQuery({
    queryKey: ['magazine-preview', previewKey],
    queryFn: () => api.magazineHtml(JSON.parse(previewKey) as MagazineOptions),
    enabled: picked.length > 0,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
    retry: 1,
  })
  const previewCurrent = previewKey === key && !preview.isPlaceholderData && Boolean(preview.data)

  const move = (from: number, to: number) =>
    setPicked((list) => {
      if (to < 0 || to >= list.length || from === to) return list
      const next = [...list]
      const [item] = next.splice(from, 1)
      next.splice(to, 0, item)
      return next
    })
  const remove = (id: number) => {
    setPicked((list) => list.filter((p) => p.id !== id))
    if (settings.cover_post_id === id) set({ cover_post_id: null })
  }

  const currentHtml = async () => (previewCurrent && preview.data ? preview.data : api.magazineHtml(body))

  const run = async (kind: Exclude<Busy, null>, work: () => Promise<void>) => {
    setBusy(kind)
    try {
      await work()
    } catch (e) {
      toast.error(kind === 'print' ? "The magazine couldn't be opened for printing" : "The file wasn't created", { description: (e as Error).message })
    } finally {
      setBusy(null)
    }
  }

  const downloadHtml = () =>
    run('html', async () => {
      saveBlob(new Blob([await currentHtml()], { type: 'text/html;charset=utf-8' }), `${fileStem(settings)}.html`)
      toast.success('HTML downloaded')
    })

  const downloadFile = (format: 'pdf' | 'docx') =>
    run(format, async () => {
      const blob = await api.magazineFile(body, format)
      saveBlob(blob, `${fileStem(settings)}.${format}`)
      toast.success(format === 'pdf' ? 'PDF downloaded' : 'Word document downloaded')
    })

  const browserPrint = () => {
    // Open the window inside the click, before any await, or pop-up blockers stop it.
    const w = window.open('', '_blank')
    if (!w) {
      toast.error('Allow pop-ups for this site to print the magazine')
      return
    }
    w.document.write('<p style="font:15px system-ui,sans-serif;padding:32px;color:#555">Preparing the magazine for printing…</p>')
    void run('print', async () => {
      try {
        const html = await currentHtml()
        w.document.open()
        w.document.write(html)
        w.document.close()
        await Promise.all(
          Array.from(w.document.images).map((img) =>
            img.complete ? null : new Promise((resolve) => {
              img.addEventListener('load', resolve, { once: true })
              img.addEventListener('error', resolve, { once: true })
            }),
          ),
        )
        await new Promise((r) => setTimeout(r, 400)) // the cover photo is a CSS background
        w.focus()
        w.print()
      } catch (e) {
        w.close()
        throw e
      }
    })
  }

  if (picked.length === 0) {
    return (
      <Empty icon={<FileText className="size-6" />} title="No stories picked" action={<Button onClick={onBack}>Pick stories</Button>}>
        Pick the stories for this issue first.
      </Empty>
    )
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(320px,400px)_1fr]">
      <div className="space-y-6">
        <Card className="space-y-4 p-5">
          <BlockHeading>Issue</BlockHeading>
          <Field label="Title">
            <Input value={settings.title} maxLength={120} onChange={(e) => set({ title: e.target.value })} />
          </Field>
          <Field label="Subtitle" hint="Optional, shown on the cover.">
            <Input value={settings.subtitle} maxLength={200} placeholder="e.g. Funding, events and founders to watch" onChange={(e) => set({ subtitle: e.target.value })} />
          </Field>
          <Field label="Issue date">
            <Input type="date" value={settings.issue_date ?? ''} onChange={(e) => set({ issue_date: e.target.value || null })} />
          </Field>
          <Field label="Editor's note" hint="Optional, shown above the contents.">
            <Textarea rows={3} maxLength={3000} value={settings.intro} onChange={(e) => set({ intro: e.target.value })} />
          </Field>

          <div>
            <span className="text-[0.8125rem] font-medium text-muted">Layout</span>
            <div role="radiogroup" aria-label="Layout" className="mt-1.5 grid grid-cols-2 gap-2">
              {([['single', 'One column'], ['columns', 'Two columns']] as const).map(([id, label]) => (
                <button
                  key={id}
                  role="radio"
                  aria-checked={settings.layout === id}
                  onClick={() => set({ layout: id })}
                  className={clsx(
                    'h-9 rounded-lg border text-sm transition-colors',
                    settings.layout === id ? 'border-accent/50 bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:text-ink',
                  )}
                >
                  {label}
                </button>
              ))}
            </div>
            <p className="mt-1 text-xs text-faint">Two columns applies to HTML and PDF. Word stays one column.</p>
          </div>
          <label className="flex items-center justify-between gap-3 text-sm">
            <span>
              Group by section
              <span className="block text-xs text-faint">Stories of one section together, with a section label.</span>
            </span>
            <Toggle checked={settings.group_by_section} onChange={(v) => set({ group_by_section: v })} label="Group by section" />
          </label>
          <label className="flex items-center justify-between gap-3 text-sm">
            <span>
              Full stories
              <span className="block text-xs text-faint">Off: a short summary of each story with its link.</span>
            </span>
            <Toggle checked={settings.full_text} onChange={(v) => set({ full_text: v })} label="Full stories" />
          </label>
        </Card>

        <DesignSetup settings={settings} set={set} />

        <QrSetup settings={settings} set={set} />

        <MagazineCover settings={settings} set={set} body={body} picked={picked} />

        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <BlockHeading>Running order · {picked.length}</BlockHeading>
            <Button size="sm" variant="ghost" icon={<ArrowLeft className="size-3.5" />} onClick={onBack}>
              Add stories
            </Button>
          </div>
          <p className="mb-3 text-xs text-faint">Drag to reorder, or use the arrows.{settings.group_by_section ? ' Sections appear in the order of their first story.' : ''}</p>
          <ol className="space-y-1.5">
            {picked.map((p, i) => (
              <li
                key={p.id}
                draggable
                onDragStart={(e) => {
                  setDragFrom(i)
                  e.dataTransfer.effectAllowed = 'move'
                }}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault()
                  if (dragFrom !== null) move(dragFrom, i)
                  setDragFrom(null)
                }}
                onDragEnd={() => setDragFrom(null)}
                className={clsx(
                  'group flex items-center gap-2 rounded-xl border border-line-soft bg-panel px-2 py-2 transition-opacity',
                  dragFrom === i && 'opacity-40',
                )}
              >
                <GripVertical className="size-4 shrink-0 cursor-grab text-faint" aria-hidden />
                <span className="w-5 shrink-0 text-right font-condensed text-xs text-faint">{i + 1}</span>
                <SafeImg src={p.image ?? undefined} className="h-10 w-14 shrink-0 rounded-md object-cover" />
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-[0.8125rem] font-medium leading-snug">{p.title}</p>
                  <p className="truncate font-condensed text-[0.6875rem] uppercase tracking-wide text-faint">{p.section} · {storyDate(p.date)}</p>
                </div>
                <div className="flex shrink-0 flex-col">
                  <button type="button" aria-label="Move up" disabled={i === 0} onClick={() => move(i, i - 1)} className="rounded p-0.5 text-faint hover:text-ink disabled:opacity-30">
                    <ArrowUp className="size-3.5" />
                  </button>
                  <button type="button" aria-label="Move down" disabled={i === picked.length - 1} onClick={() => move(i, i + 1)} className="rounded p-0.5 text-faint hover:text-ink disabled:opacity-30">
                    <ArrowDown className="size-3.5" />
                  </button>
                </div>
                <button type="button" aria-label={`Remove “${p.title}”`} onClick={() => remove(p.id)} className="rounded p-1 text-faint hover:bg-danger/10 hover:text-danger">
                  <X className="size-3.5" />
                </button>
              </li>
            ))}
          </ol>
        </Card>
      </div>

      <Card className="overflow-hidden lg:sticky lg:top-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line-soft px-4 py-3">
          <div className="flex items-center gap-2 text-sm">
            <span className="font-medium">Preview</span>
            {preview.isFetching && <LoaderCircle className="size-3.5 animate-spin text-faint" aria-label="Updating" />}
            <span className="text-xs text-faint">{plural(picked.length, 'story', 'stories')}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="ghost" icon={<RefreshCw className="size-3.5" />} onClick={() => preview.refetch()} tip={{ title: 'Refresh preview', description: 'Fetch the stories again from potomac24.com.' }}>
              Refresh
            </Button>
            <Button size="sm" icon={<Code2 className="size-3.5" />} loading={busy === 'html'} disabled={busy !== null} onClick={downloadHtml} tip={{ title: 'Download HTML', description: 'One web page with the whole issue. Opens in any browser; photos load from potomac24.com.' }}>
              HTML
            </Button>
            <Button size="sm" icon={<Printer className="size-3.5" />} loading={busy === 'print'} disabled={busy !== null} onClick={browserPrint} tip={{ title: 'Print / Save as PDF (browser)', description: 'Opens the issue in a new tab with the print dialog. Choose “Save as PDF” and turn on “Background graphics” for the cover.' }}>
              Print / PDF
            </Button>
            <Button size="sm" icon={<FileDown className="size-3.5" />} loading={busy === 'pdf'} disabled={busy !== null} onClick={() => downloadFile('pdf')} tip={{ title: 'PDF (server)', description: 'Made on the server with page numbers in the contents. Takes a few seconds per story (photos are downloaded).' }}>
              PDF
            </Button>
            <Button size="sm" variant="primary" icon={<FileText className="size-3.5" />} loading={busy === 'docx'} disabled={busy !== null} onClick={() => downloadFile('docx')} tip={{ title: 'Word document', description: 'An editable .docx with photos, links and page numbers.' }}>
              Word
            </Button>
          </div>
        </div>
        {preview.isError && !preview.data ? (
          <div className="flex h-[70vh] flex-col items-center justify-center gap-3 p-6 text-center text-sm">
            <p className="text-danger">The preview couldn't be built.</p>
            <p className="max-w-md text-muted">{(preview.error as Error).message}</p>
            <Button size="sm" onClick={() => preview.refetch()}>Try again</Button>
          </div>
        ) : preview.data ? (
          <iframe
            title="Magazine preview"
            srcDoc={preview.data}
            sandbox="allow-popups allow-popups-to-escape-sandbox allow-same-origin"
            className={clsx('h-[78vh] w-full bg-[#ece8e1] transition-opacity', preview.isFetching && 'opacity-70')}
          />
        ) : (
          <div className="flex h-[70vh] items-center justify-center gap-2 text-sm text-muted">
            <LoaderCircle className="size-4 animate-spin" /> Building the preview…
          </div>
        )}
      </Card>
    </div>
  )
}
