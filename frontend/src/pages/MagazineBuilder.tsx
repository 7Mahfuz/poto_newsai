import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowDown, ArrowLeft, ArrowUp, Code2, FileDown, FileText, GripVertical, LoaderCircle, Printer, RefreshCw, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { Button, Card, Empty, Eyebrow, Field, Input, Select, SafeImg, Textarea, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { plural } from '../lib/format'
import { fileStem, saveBlob, storyDate, useDebounced } from '../lib/magazine'
import type { IssueSettings } from '../lib/magazine'
import type { MagazineOptions, MagazinePost } from '../lib/types'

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

  const withPhotos = picked.filter((p) => p.image)

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(320px,400px)_1fr]">
      <div className="space-y-6">
        <Card className="space-y-4 p-5">
          <Eyebrow>Issue</Eyebrow>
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
          <Field label="Cover photo">
            <Select value={settings.cover_post_id ?? ''} onChange={(e) => set({ cover_post_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="">First story with a photo</option>
              {withPhotos.map((p) => (
                <option key={p.id} value={p.id}>{p.title.slice(0, 80)}</option>
              ))}
            </Select>
          </Field>

          <div>
            <span className="text-[13px] font-medium text-muted">Layout</span>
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

        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between gap-2">
            <Eyebrow>Running order · {picked.length}</Eyebrow>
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
                <span className="w-5 shrink-0 text-right font-mono text-[11px] text-faint">{i + 1}</span>
                <SafeImg src={p.image ?? undefined} className="h-10 w-14 shrink-0 rounded-md object-cover" />
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-[13px] font-medium leading-snug">{p.title}</p>
                  <p className="truncate font-mono text-[10px] uppercase tracking-wider text-faint">{p.section} · {storyDate(p.date)}</p>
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
