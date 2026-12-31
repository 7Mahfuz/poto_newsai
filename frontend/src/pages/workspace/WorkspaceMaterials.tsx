import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  CalendarDays,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  ClipboardPaste,
  Eye,
  FileSignature,
  History,
  Hourglass,
  LoaderCircle,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Sparkles,
  Square,
  Trash2,
  Upload,
  UserCheck,
  Users,
  X,
} from 'lucide-react'
import { useRef, useState } from 'react'
import type { DragEvent, ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { Button, Field, Input, Select, Skeleton, Textarea, Toggle } from '../../components/ui'
import { api as mainApi } from '../../lib/api'
import { useConfirm } from '../../lib/confirm'
import { prepareImage, toBase64 } from '../../lib/files'
import { ago, plural } from '../../lib/format'
import { longDuration } from '../../lib/mediaPlan'
import * as queue from '../../lib/mediaQueue'
import { ACCEPT, KIND_LABEL, bytes, extOf, isMediaFile, ws as api } from '../../lib/workspace'
import type { Speaker, SuggestedSpeaker, Workspace, WorkspaceItem } from '../../lib/workspace'
import { IconButton, KindIcon, Modal } from './shared'

const MAX_DOC_MB = 20

export function WorkspaceMaterials({ w, speakersOpen, setSpeakersOpen }: { w: Workspace; speakersOpen: boolean; setSpeakersOpen: (v: boolean) => void }) {
  return (
    <div className="space-y-3">
      <EventDetails w={w} />
      <SpeakersCard w={w} open={speakersOpen} setOpen={setSpeakersOpen} />
      <MaterialsCard w={w} />
      <DraftsCard w={w} />
    </div>
  )
}

function Section({ title, icon, count, children, open, onToggle, action }: { title: string; icon: ReactNode; count?: ReactNode; children: ReactNode; open: boolean; onToggle: () => void; action?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-line-soft bg-panel/80">
      <div className="flex items-center gap-2 px-4 py-3">
        <button type="button" onClick={onToggle} aria-expanded={open} className="flex min-w-0 flex-1 items-center gap-2 text-left">
          <span className="text-accent">{icon}</span>
          <span className="shrink-0 text-sm font-semibold">{title}</span>
          {count != null && <span className="min-w-0 truncate font-condensed text-xs text-faint">{count}</span>}
          <ChevronDown className={clsx('ml-auto size-4 text-faint transition-transform', !open && '-rotate-90')} />
        </button>
        {action}
      </div>
      {open && <div className="border-t border-line-soft px-4 py-3">{children}</div>}
    </section>
  )
}

// ---- Event details ----------------------------------------------------------------------------------------

function EventDetails({ w }: { w: Workspace }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(!w.event_title && !w.organization && w.item_list.length === 0)
  const [f, setF] = useState({ event_title: w.event_title ?? '', organization: w.organization ?? '', event_date: w.event_date ?? '', location: w.location ?? '', notes: w.notes ?? '' })
  const dirty =
    f.event_title !== (w.event_title ?? '') || f.organization !== (w.organization ?? '') || f.event_date !== (w.event_date ?? '') || f.location !== (w.location ?? '') || f.notes !== (w.notes ?? '')
  const save = useMutation({
    mutationFn: () => api.update(w.id, { ...f, event_date: f.event_date || null }),
    onSuccess: (data) => {
      qc.setQueryData(['workspace', w.id], data)
      qc.invalidateQueries({ queryKey: ['workspaces'] })
      toast.success('Event details saved', { description: 'The AI uses them in every answer and as facts in the article.' })
    },
    onError: (e: Error) => toast.error("They weren't saved", { description: e.message }),
  })
  const summary = [w.event_title, w.organization, w.event_date, w.location].filter(Boolean).join(' · ')
  return (
    <Section title="Event details" icon={<CalendarDays className="size-4" />} count={!open ? summary || 'not filled in' : undefined} open={open} onToggle={() => setOpen((v) => !v)}>
      {!open ? null : (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Field label="Event or interview">
            <Input value={f.event_title} onChange={(e) => setF({ ...f, event_title: e.target.value })} maxLength={300} placeholder="e.g. TEDCO Rural Founders Pitch Night" />
          </Field>
          <div className="grid grid-cols-2 gap-2">
            <Field label="Host">
              <Input value={f.organization} onChange={(e) => setF({ ...f, organization: e.target.value })} maxLength={300} placeholder="Organization" />
            </Field>
            <Field label="Date">
              <Input type="date" value={f.event_date} onChange={(e) => setF({ ...f, event_date: e.target.value })} />
            </Field>
          </div>
          <Field label="Place">
            <Input value={f.location} onChange={(e) => setF({ ...f, location: e.target.value })} maxLength={300} placeholder="e.g. Frostburg State University, Md." />
          </Field>
          <Field label="Brief for the AI" hint="Angle, audience, what matters. Used in every answer.">
            <Textarea value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} rows={3} maxLength={5000} placeholder="e.g. Focus on what the fund means for western Maryland founders." />
          </Field>
          <div className="flex justify-end">
            <Button size="sm" type="submit" variant="primary" loading={save.isPending} disabled={!dirty} disabledReason="Nothing changed yet.">
              Save details
            </Button>
          </div>
        </form>
      )}
    </Section>
  )
}

// ---- Speakers ---------------------------------------------------------------------------------------------

const CONF = { high: 'text-success', medium: 'text-warning', low: 'text-danger' } as const

function SpeakersCard({ w, open, setOpen }: { w: Workspace; open: boolean; setOpen: (v: boolean) => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [rows, setRows] = useState<Speaker[]>(w.speakers)
  const [suggested, setSuggested] = useState<SuggestedSpeaker[] | null>(null)
  const saved = JSON.stringify(rows) === JSON.stringify(w.speakers)
  const labelled = w.speakers.filter((s) => s.label && s.name).length
  const refresh = () => qc.invalidateQueries({ queryKey: ['workspace', w.id] })

  const suggest = useMutation({
    mutationFn: () => api.suggestSpeakers(w.id),
    onSuccess: (r) => {
      setSuggested(r.speakers)
      if (!r.speakers.length) toast.info('No speakers found', { description: 'Add the agenda or a transcript with introductions, or type them in.' })
    },
    onError: (e: Error) => toast.error("Speakers weren't found", { description: e.message }),
  })
  const save = useMutation({
    mutationFn: (list: Speaker[]) => api.saveSpeakers(w.id, list),
    onSuccess: (list) => {
      setRows(list)
      refresh()
      toast.success('Speakers saved', { description: 'The AI now uses these names everywhere.' })
    },
    onError: (e: Error) => toast.error("Speakers weren't saved", { description: e.message }),
  })
  const apply = useMutation({
    mutationFn: () => api.applySpeakers(w.id),
    onSuccess: (r) => {
      refresh()
      toast.success(r.changed ? `Names put in ${plural(r.changed, 'place')}` : 'Nothing to change', {
        description: r.changed ? 'The transcripts now show names instead of Speaker 1, Speaker 2…' : 'No transcript line used those labels.',
      })
    },
    onError: (e: Error) => toast.error("Names weren't put in", { description: e.message }),
  })

  const adopt = (s: SuggestedSpeaker) => {
    setRows((r) => {
      const i = r.findIndex((x) => (s.label && x.label === s.label) || (s.name && x.name === s.name))
      const row = { label: s.label, name: s.name, role: s.role }
      return i >= 0 ? r.map((x, j) => (j === i ? row : x)) : [...r, row]
    })
  }

  return (
    <Section
      title="Speakers"
      icon={<Users className="size-4" />}
      count={w.speakers.length || undefined}
      open={open}
      onToggle={() => setOpen(!open)}
    >
      <div className="space-y-3">
        <p className="text-xs text-muted">Confirmed names are used in answers, quotes and articles. Transcript labels (Speaker 1…) can be swapped for the names.</p>
        {rows.length > 0 && (
          <div className="space-y-1.5">
            {rows.map((s, i) => (
              <div key={i} className="grid grid-cols-[5.5rem_1fr_auto] items-start gap-1.5">
                <input aria-label="Transcript label" value={s.label} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} placeholder="Speaker 1" maxLength={60} className="h-8 rounded-md border border-line bg-panel px-2 font-condensed text-xs focus:border-accent/60 focus:outline-none" />
                <div className="space-y-1">
                  <input aria-label="Name" value={s.name} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} placeholder="Full name" maxLength={120} className="h-8 w-full rounded-md border border-line bg-panel px-2 text-sm focus:border-accent/60 focus:outline-none" />
                  <input aria-label="Role" value={s.role} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, role: e.target.value } : x)))} placeholder="Title, organization" maxLength={200} className="h-7 w-full rounded-md border border-line-soft bg-panel px-2 text-xs text-muted focus:border-accent/60 focus:outline-none" />
                </div>
                <IconButton label="Remove" onClick={() => setRows(rows.filter((_, j) => j !== i))}><X className="size-3.5" /></IconButton>
              </div>
            ))}
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          <Button size="sm" icon={<Plus className="size-3.5" />} onClick={() => setRows([...rows, { label: '', name: '', role: '' }])}>Add</Button>
          <Button size="sm" icon={<Sparkles className="size-3.5" />} loading={suggest.isPending} onClick={() => suggest.mutate()} disabled={!w.item_list.length} disabledReason="Attach the agenda or a transcript first." tip={{ title: 'Find speakers with AI', description: 'Reads the agenda, bios and introductions in the transcripts and suggests who is who, with how sure it is.', effect: 'ai' }}>
            Find with AI
          </Button>
          <Button size="sm" variant="primary" onClick={() => save.mutate(rows)} loading={save.isPending} disabled={saved} disabledReason="No changes to save.">Save</Button>
        </div>
        {suggested && suggested.length > 0 && (
          <div className="rounded-xl border border-accent/25 bg-accent/5 p-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="text-xs font-medium">AI suggestions. Check each one</span>
              <button type="button" className="text-xs font-medium text-accent hover:underline" onClick={() => { suggested.forEach(adopt); setSuggested(null) }}>Use all</button>
            </div>
            <ul className="space-y-2">
              {suggested.map((s, i) => (
                <li key={i} className="flex items-start gap-2 text-xs">
                  <div className="min-w-0 flex-1">
                    <div>
                      {s.label && <span className="mr-1 font-condensed text-faint">{s.label} →</span>}
                      <span className="font-medium text-ink">{s.name || 'name unknown'}</span>
                      {s.role && <span className="text-muted">, {s.role}</span>}
                      <span className={clsx('ml-1.5 font-condensed text-[0.6875rem] uppercase', CONF[s.confidence])}>{s.confidence}</span>
                    </div>
                    {s.evidence && <div className="mt-0.5 text-faint">{s.evidence}</div>}
                  </div>
                  <button type="button" className="shrink-0 rounded-md border border-line px-2 py-0.5 hover:bg-panel-2" onClick={() => { adopt(s); setSuggested(suggested.filter((_, j) => j !== i)) }}>Use</button>
                </li>
              ))}
            </ul>
            <p className="mt-2 text-[0.6875rem] text-faint">Press Save after choosing.</p>
          </div>
        )}
        {labelled > 0 && saved && (
          <Button
            size="sm"
            variant="ghost"
            icon={<UserCheck className="size-3.5" />}
            loading={apply.isPending}
            tip={{ title: 'Put names into the transcripts', description: 'Replaces labels like "Speaker 2:" in every transcript with the confirmed name.' }}
            onClick={async () => {
              if (await confirm({ title: 'Put the names into the transcripts?', body: `Lines starting with ${w.speakers.filter((s) => s.label && s.name).map((s) => `“${s.label}:”`).join(', ')} will start with the confirmed names instead. You can still edit a transcript by hand afterwards.`, confirmLabel: 'Put names in' }))
                apply.mutate()
            }}
          >
            Put names into transcripts
          </Button>
        )}
      </div>
    </Section>
  )
}

// ---- Materials --------------------------------------------------------------------------------------------

function MaterialsCard({ w }: { w: Workspace }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [open, setOpen] = useState(true)
  const [speakerMode, setSpeakerMode] = useState(false)
  const [uploading, setUploading] = useState<string[]>([])
  const [paste, setPaste] = useState(false)
  const [saved, setSaved] = useState(false)
  const [viewing, setViewing] = useState<WorkspaceItem | null>(null)
  const [drag, setDrag] = useState(false)
  const fileRef = useRef<HTMLInputElement>(null)
  const jobs = queue.useMediaJobs(w.id)
  const refresh = () => qc.invalidateQueries({ queryKey: ['workspace', w.id] })

  const addFiles = async (files: File[]) => {
    const media = files.filter(isMediaFile)
    const docs = files.filter((f) => !isMediaFile(f))
    if (media.length) {
      queue.enqueue(w.id, media, speakerMode)
      toast.success(`${plural(media.length, 'recording')} added`, { description: 'Transcribing part by part. You can keep chatting meanwhile.' })
    }
    for (const f of docs) {
      if (f.size > MAX_DOC_MB * 1024 * 1024) {
        toast.error(`${f.name} is too large`, { description: `Documents and pictures can be up to ${MAX_DOC_MB} MB.` })
        continue
      }
      setUploading((u) => [...u, f.name])
      try {
        let blob: Blob = f
        let name = f.name
        if (/^(jpe?g|png|webp)$/.test(extOf(f.name))) {
          blob = await prepareImage(f).catch(() => f) // smaller pictures still read well, and fit in the article
          if (blob !== f && blob.type === 'image/jpeg') name = f.name.replace(/\.\w+$/, '.jpg')
        }
        const item = await api.addFile(w.id, name, await toBase64(blob))
        if (item.meta.warning) toast.warning(`${f.name} added with a note`, { description: item.meta.warning })
        else toast.success(`${f.name} added`, { description: `${KIND_LABEL[item.kind]} · ${item.words.toLocaleString()} words read` })
      } catch (e) {
        toast.error(`${f.name} wasn't added`, { description: (e as Error).message })
      } finally {
        setUploading((u) => u.filter((n) => n !== f.name))
        refresh()
      }
    }
  }

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setDrag(false)
    void addFiles([...e.dataTransfer.files])
  }

  const toggle = useMutation({
    mutationFn: (it: WorkspaceItem) => api.updateItem(w.id, it.id, { enabled: !it.enabled }),
    onSuccess: () => refresh(),
    onError: (e: Error) => toast.error("It wasn't changed", { description: e.message }),
  })
  const remove = useMutation({
    mutationFn: (it: WorkspaceItem) => api.removeItem(w.id, it.id),
    onSuccess: () => refresh(),
    onError: (e: Error) => toast.error("It wasn't removed", { description: e.message }),
  })

  const items = w.item_list
  return (
    <Section
      title="Materials"
      icon={<Upload className="size-4" />}
      count={items.length || undefined}
      open={open}
      onToggle={() => setOpen((v) => !v)}
    >
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setDrag(true)
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={clsx('space-y-3 rounded-xl transition-colors', drag && 'bg-accent/5 outline-2 outline-dashed outline-accent/50')}
      >
        <div className="flex flex-wrap gap-2">
          <input ref={fileRef} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => { void addFiles([...(e.target.files ?? [])]); e.target.value = '' }} />
          <Button size="sm" variant="primary" icon={<Plus className="size-3.5" />} onClick={() => fileRef.current?.click()} tip={{ title: 'Add files', description: 'PDF, Word, PowerPoint, Excel, text, pictures, audio and video. Hours-long recordings are fine. You can also drop files here.' }}>
            Add files
          </Button>
          <Button size="sm" icon={<ClipboardPaste className="size-3.5" />} onClick={() => setPaste(true)} tip={{ title: 'Paste text', description: 'A press release, an email, notes, or a transcript from another app.' }}>Paste</Button>
          <Button size="sm" icon={<History className="size-3.5" />} onClick={() => setSaved(true)} tip={{ title: 'Saved transcript', description: 'Bring in a transcript from the Record & transcribe page.' }}>Saved</Button>
        </div>
        <label className="flex items-start gap-2 text-xs text-muted">
          <Toggle checked={speakerMode} onChange={setSpeakerMode} label="Label who is speaking" tip={{ title: 'Label who is speaking', description: 'For new recordings: the AI marks each change of speaker (Speaker 1, 2… or names it knows). Slower, and uses more of the free daily AI limit. Off: the fastest transcription, with times but no speaker labels.' }} />
          <span>Label who is speaking in new recordings <span className="text-faint">(slower)</span></span>
        </label>

        {jobs.map((j) => <MediaJobRow key={j.key} j={j} />)}
        {uploading.map((n) => (
          <div key={n} className="flex items-center gap-2 rounded-lg bg-panel-2/60 px-2.5 py-2 text-xs text-muted">
            <LoaderCircle className="size-3.5 animate-spin text-accent" /> Reading {n}…
          </div>
        ))}

        {items.length === 0 && !jobs.length && !uploading.length ? (
          <p className="rounded-lg border border-dashed border-line px-3 py-6 text-center text-xs text-faint">
            Drop the agenda, speaker bios, photos and recordings here.
          </p>
        ) : (
          <ul className="space-y-1">
            {items.map((it) => {
              const job = jobs.find((j) => j.wsId === w.id && j.title === it.filename && !['done'].includes(j.status))
              return (
                <li key={it.id} className={clsx('group rounded-lg border px-2.5 py-2', it.enabled ? 'border-transparent hover:bg-panel-2/50' : 'border-dashed border-line opacity-60')}>
                  <div className="flex items-start gap-2">
                    <span className="mt-0.5 font-condensed text-[0.6875rem] text-faint">M{it.n}</span>
                    <KindIcon kind={it.kind} className={clsx('mt-0.5', it.kind === 'transcript' ? 'text-accent' : 'text-muted')} />
                    <button type="button" onClick={() => setViewing(it)} className="min-w-0 flex-1 text-left">
                      <div className="truncate text-sm font-medium">{it.title}</div>
                      <div className="mt-0.5 font-condensed text-xs text-faint">
                        {[
                          KIND_LABEL[it.kind],
                          it.words ? `${it.words.toLocaleString()} words` : null,
                          it.meta.pages ? plural(it.meta.pages, 'page') : null,
                          it.meta.slides ? plural(it.meta.slides, 'slide') : null,
                          it.meta.duration_seconds ? longDuration(it.meta.duration_seconds) : null,
                        ]
                          .filter(Boolean)
                          .map((s) => s!.replace(/ /g, ' ')) // "1 min" stays on one line
                          .join(' · ')}
                      </div>
                    </button>
                    <Toggle checked={it.enabled} onChange={() => toggle.mutate(it)} label={it.enabled ? 'The AI reads this' : 'The AI skips this'} tip={{ title: it.enabled ? 'The AI reads this' : 'Switched off', description: it.enabled ? 'Switch off to leave it out of answers and articles (an old agenda, an off-the-record part).' : 'Switch on to use it again.' }} />
                    <IconButton
                      label="Remove"
                      desc="Remove it from this workspace."
                      danger
                      disabled={it.status === 'transcribing' && Boolean(job)}
                      disabledReason="Stop the transcription first."
                      onClick={async () => {
                        if (await confirm({ title: `Remove “${it.title}”?`, body: it.kind === 'transcript' ? 'The transcript text is deleted from this workspace. Drafts already written keep their text.' : 'It is removed from this workspace.', confirmLabel: 'Remove', tone: 'danger' }))
                          remove.mutate(it)
                      }}
                    >
                      <Trash2 className="size-3.5" />
                    </IconButton>
                  </div>
                  {it.status === 'transcribing' && !job && (
                    <p className="mt-1.5 flex items-start gap-1.5 rounded-md bg-warning/10 px-2 py-1 text-[0.6875rem] text-warning">
                      <Pause className="mt-px size-3 shrink-0" />
                      <span>
                        Paused at part {it.meta.parts_done ?? 0} of {it.meta.parts_total ?? '?'}. Add the same file again to carry on, or{' '}
                        <button type="button" className="underline" onClick={async () => { await api.finishMedia(w.id, it.id, true); refresh() }}>keep what's done</button>.
                      </span>
                    </p>
                  )}
                  {it.meta.warning && (
                    <p className="mt-1.5 flex items-start gap-1.5 text-[0.6875rem] text-warning">
                      <CircleAlert className="mt-px size-3 shrink-0" /> {it.meta.warning}
                    </p>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
      <PasteDialog open={paste} wsId={w.id} onClose={() => setPaste(false)} onAdded={refresh} />
      <SavedDialog open={saved} wsId={w.id} onClose={() => setSaved(false)} onAdded={refresh} />
      <ItemDialog item={viewing} wsId={w.id} onClose={() => setViewing(null)} onSaved={refresh} />
    </Section>
  )
}

function MediaJobRow({ j }: { j: queue.MediaJob }) {
  const pct = j.partsTotal ? Math.round((j.partsDone / j.partsTotal) * 100) : 0
  const active = j.status === 'preparing' || j.status === 'sending' || j.status === 'waiting'
  return (
    <div className={clsx('rounded-lg border px-2.5 py-2 text-xs', j.status === 'error' ? 'border-danger/30 bg-danger/5' : j.status === 'paused' ? 'border-accent/30 bg-accent/5' : 'border-line-soft bg-panel-2/40')}>
      <div className="flex items-center gap-2">
        {active ? <LoaderCircle className="size-3.5 shrink-0 animate-spin text-accent" /> : j.status === 'done' ? <CircleCheck className="size-3.5 shrink-0 text-success" /> : j.status === 'paused' ? <Pause className="size-3.5 shrink-0 text-accent" /> : <CircleAlert className="size-3.5 shrink-0 text-danger" />}
        <span className="min-w-0 flex-1 truncate font-medium">{j.title}</span>
        <span className="font-condensed text-faint">{bytes(j.file.size)}{j.duration ? ` · ${longDuration(j.duration)}` : ''}</span>
      </div>
      {j.partsTotal > 0 && (
        <div className="mt-1.5 flex items-center gap-2">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-accent transition-all" style={{ width: `${pct}%` }} /></div>
          <span className="font-condensed text-[0.6875rem] text-faint">{j.partsDone}/{j.partsTotal}</span>
        </div>
      )}
      {(j.message || j.status === 'done' || j.status === 'stopped') && (
        <p className={clsx('mt-1', j.status === 'error' ? 'text-danger' : 'text-muted')}>
          {j.status === 'done' ? 'Transcribed.' : j.status === 'stopped' ? 'Stopped; what was done is kept.' : j.message}
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        {(j.status === 'paused' || j.status === 'error') && (
          <Button size="sm" icon={<Play className="size-3.5" />} onClick={() => queue.resume(j.key)}>{j.status === 'paused' ? 'Continue' : 'Try again'}</Button>
        )}
        {(active || j.status === 'paused' || j.status === 'error') && j.partsDone > 0 && (
          <Button size="sm" variant="ghost" icon={<Square className="size-3.5" />} onClick={() => queue.stop(j.key).catch((e: Error) => toast.error("It didn't stop", { description: e.message }))} tip={{ title: 'Stop and keep', description: 'Stop here and keep the parts already transcribed as the transcript.' }}>
            Stop &amp; keep
          </Button>
        )}
        {!active && <Button size="sm" variant="ghost" icon={<X className="size-3.5" />} onClick={() => queue.dismiss(j.key)}>Hide</Button>}
      </div>
    </div>
  )
}

function PasteDialog({ open, wsId, onClose, onAdded }: { open: boolean; wsId: number; onClose: () => void; onAdded: () => void }) {
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [kind, setKind] = useState<'note' | 'transcript' | 'document'>('document')
  const add = useMutation({
    mutationFn: () => api.addText(wsId, { title, text, kind }),
    onSuccess: () => {
      toast.success('Added')
      setTitle('')
      setText('')
      onAdded()
      onClose()
    },
    onError: (e: Error) => toast.error("It wasn't added", { description: e.message }),
  })
  return (
    <Modal open={open} title="Paste text" onClose={onClose} wide>
      <form className="space-y-3 p-5" onSubmit={(e) => { e.preventDefault(); add.mutate() }}>
        <div className="grid gap-3 sm:grid-cols-[1fr_12rem]">
          <Field label="Title (optional)"><Input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={300} placeholder="e.g. Press release from TEDCO" /></Field>
          <Field label="What is it?">
            <Select value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="document">Document or press release</option>
              <option value="transcript">Transcript (what was said)</option>
              <option value="note">My notes</option>
            </Select>
          </Field>
        </div>
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={14} placeholder="Paste here…" aria-label="Text" />
        <div className="flex items-center justify-between gap-2">
          <span className="font-condensed text-xs text-faint">{text.trim() ? `${text.trim().split(/\s+/).length.toLocaleString()} words` : ''}</span>
          <div className="flex gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" loading={add.isPending} disabled={!text.trim()} disabledReason="Paste some text first.">Add</Button>
          </div>
        </div>
      </form>
    </Modal>
  )
}

function SavedDialog({ open, wsId, onClose, onAdded }: { open: boolean; wsId: number; onClose: () => void; onAdded: () => void }) {
  const list = useQuery({ queryKey: ['recordings'], queryFn: mainApi.recordings, enabled: open })
  const add = useMutation({
    mutationFn: (id: number) => api.addSavedTranscript(wsId, id),
    onSuccess: (it) => {
      toast.success(`${it.title} added`)
      onAdded()
      onClose()
    },
    onError: (e: Error) => toast.error("It wasn't added", { description: e.message }),
  })
  return (
    <Modal open={open} title="Add a saved transcript" onClose={onClose}>
      <div className="max-h-[60vh] space-y-1 overflow-y-auto p-3">
        {list.isLoading ? (
          [0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)
        ) : !list.data?.length ? (
          <p className="p-4 text-sm text-faint">
            Nothing saved yet. Record on the <Link to="/record" className="text-accent underline">Record &amp; transcribe</Link> page and press Save.
          </p>
        ) : (
          list.data.map((r) => (
            <button key={r.id} type="button" disabled={add.isPending} onClick={() => add.mutate(r.id)} className="block w-full rounded-lg px-3 py-2 text-left hover:bg-panel-2 disabled:opacity-50">
              <div className="truncate text-sm font-medium">{r.title}</div>
              <div className="font-condensed text-xs text-faint">{ago(r.updated_at)} · {r.words.toLocaleString()} words{r.duration_seconds ? ` · ${longDuration(r.duration_seconds)}` : ''}</div>
            </button>
          ))
        )}
      </div>
    </Modal>
  )
}

function ItemDialog({ item, wsId, onClose, onSaved }: { item: WorkspaceItem | null; wsId: number; onClose: () => void; onSaved: () => void }) {
  const full = useQuery({ queryKey: ['workspace-item', wsId, item?.id], queryFn: () => api.item(wsId, item!.id), enabled: Boolean(item) })
  const [edit, setEdit] = useState<{ title: string; text: string } | null>(null)
  const save = useMutation({
    mutationFn: () => api.updateItem(wsId, item!.id, edit!),
    onSuccess: () => {
      toast.success('Saved')
      setEdit(null)
      full.refetch()
      onSaved()
    },
    onError: (e: Error) => toast.error("It wasn't saved", { description: e.message }),
  })
  const close = () => {
    setEdit(null)
    onClose()
  }
  const canEdit = item && item.kind !== 'image' && item.status !== 'transcribing'
  return (
    <Modal open={Boolean(item)} title={item ? `M${item.n} · ${item.title}` : ''} onClose={close} wide>
      {item && (
        <div className="space-y-3 p-5">
          {item.upload_url && <img src={item.upload_url} alt={item.title} className="max-h-72 rounded-lg border border-line-soft object-contain" />}
          <div className="flex flex-wrap gap-x-3 gap-y-1 font-condensed text-xs text-faint">
            <span>{KIND_LABEL[item.kind]}</span>
            {item.filename && <span>{item.filename}</span>}
            {item.size ? <span>{bytes(item.size)}</span> : null}
            {item.meta.read_by && <span>read by {item.meta.read_by}</span>}
            {item.meta.transcribed_with?.length ? <span>transcribed by {item.meta.transcribed_with.join(', ')}</span> : null}
          </div>
          {edit ? (
            <>
              <Input value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} maxLength={300} aria-label="Title" />
              <Textarea value={edit.text} onChange={(e) => setEdit({ ...edit, text: e.target.value })} rows={18} aria-label="Text" className="font-mono text-[0.8125rem]" />
              <div className="flex justify-end gap-2">
                <Button variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
                <Button variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save</Button>
              </div>
            </>
          ) : full.isLoading ? (
            <Skeleton className="h-64" />
          ) : (
            <>
              <pre className="max-h-[55vh] overflow-y-auto rounded-lg border border-line-soft bg-panel-2/40 p-3 font-sans text-sm whitespace-pre-wrap">{full.data?.text || (item.kind === 'image' ? 'The AI found no text in this picture.' : 'No text.')}</pre>
              <div className="flex justify-end gap-2">
                {canEdit && full.data && (
                  <Button icon={<Eye className="size-4" />} onClick={() => setEdit({ title: full.data!.title, text: full.data!.text })} tip={{ title: 'Edit', description: 'Fix a misheard name or remove an off-the-record part.' }}>Edit</Button>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </Modal>
  )
}

// ---- Drafts -----------------------------------------------------------------------------------------------

function DraftsCard({ w }: { w: Workspace }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(true)
  const retry = useMutation({
    mutationFn: (jobId: number) => mainApi.retryDraftJob(jobId),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['workspace', w.id] }),
    onError: (e: Error) => toast.error("It didn't restart", { description: e.message }),
  })
  if (!w.drafts.length) return null
  return (
    <Section title="Drafts" icon={<FileSignature className="size-4" />} count={w.drafts.length} open={open} onToggle={() => setOpen((v) => !v)}>
      <ul className="space-y-2">
        {w.drafts.map((d) => (
          <li key={d.job_id} className="flex items-start gap-2 text-sm">
            {d.status === 'done' ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" /> : d.status === 'failed' ? <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" /> : d.status === 'waiting' ? <Hourglass className="mt-0.5 size-4 shrink-0 text-accent" /> : <LoaderCircle className="mt-0.5 size-4 shrink-0 animate-spin text-accent" />}
            <div className="min-w-0 flex-1">
              {d.status === 'done' && d.article_id ? (
                <Link to={`/review/${d.article_id}`} className="font-medium hover:text-accent">{d.headline}</Link>
              ) : (
                <span className={clsx(d.status === 'failed' && 'text-danger')}>
                  {d.status === 'failed' || d.status === 'waiting' ? d.error : d.status === 'queued' ? 'Waiting its turn…' : d.step === 'writing' ? 'AI is writing…' : 'Reading the material…'}
                </span>
              )}
              <div className="font-condensed text-xs text-faint">{ago(d.created_at)}{d.article_status ? ` · ${d.article_status === 'draft' ? 'in review' : d.article_status}` : ''}</div>
            </div>
            {d.status === 'failed' && (
              <IconButton label="Try again" onClick={() => retry.mutate(d.job_id)}><RotateCcw className="size-3.5" /></IconButton>
            )}
          </li>
        ))}
      </ul>
    </Section>
  )
}
