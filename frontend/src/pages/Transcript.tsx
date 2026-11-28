import { useMutation } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, FileUp, ImagePlus, LoaderCircle, ScrollText, Star, Trash2, WandSparkles, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { DragEvent, ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, Field, Input, PageHeader, Select, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import type { Tone } from '../lib/types'

// Keep in step with backend/app/services/transcript.py
const MIN_CHARS = 200
const MAX_CHARS = 72_000
const MAX_PHOTOS = 5
const WORDS_PER_MINUTE = 140
const DRAFT_KEY = 'newsai.transcript-draft'
const TEXT_EXT = ['.txt', '.md', '.vtt', '.srt']

const SUGGESTIONS = [
  'Lead with the main announcement or decision.',
  'Write for founders and small-business owners.',
  'Include what readers need to do next (deadlines, how to apply).',
  'Keep it under 300 words.',
  'Mention every funding amount that was announced.',
]

const STEPS = [
  { after: 0, label: 'Reading the transcript' },
  { after: 4, label: 'Pulling out facts, speakers and quotes' },
  { after: 25, label: 'Writing the story' },
  { after: 45, label: 'Checking wording and facts' },
  { after: 60, label: 'Finding photos' },
]

type Fields = { transcript: string; title: string; organization: string; event_date: string; location: string; instructions: string; tone: Tone }
const EMPTY: Fields = { transcript: '', title: '', organization: '', event_date: '', location: '', instructions: '', tone: 'neutral' }

type Photo = {
  key: string
  name: string
  preview: string
  status: 'uploading' | 'ready' | 'error'
  uploadId?: string
  error?: string
  caption: string
  credit: string
  file: File
}

function loadDraft(): Fields {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    return raw ? { ...EMPTY, ...JSON.parse(raw) } : EMPTY
  } catch {
    return EMPTY
  }
}

function saveDraft(f: Fields) {
  try {
    localStorage.setItem(DRAFT_KEY, JSON.stringify(f))
  } catch {
    /* private mode or storage full: the page still works, it just won't remember the text */
  }
}

function clearDraft() {
  try {
    localStorage.removeItem(DRAFT_KEY)
  } catch {
    /* ignore */
  }
}

const toBase64 = (blob: Blob) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result))
    r.onerror = () => reject(new Error('The file could not be read.'))
    r.readAsDataURL(blob)
  })

/** Shrink big phone photos before upload (max 2000px, JPEG). GIFs are sent as they are. */
async function prepareImage(file: File): Promise<Blob> {
  if (file.type === 'image/gif') return file
  const url = URL.createObjectURL(file)
  try {
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const i = new Image()
      i.onload = () => resolve(i)
      i.onerror = () => reject(new Error("This file doesn't look like an image."))
      i.src = url
    })
    const scale = Math.min(1, 2000 / Math.max(img.naturalWidth, img.naturalHeight))
    if (scale === 1 && file.size < 1.5 * 1024 * 1024 && /jpe?g|webp/.test(file.type)) return file
    const canvas = document.createElement('canvas')
    canvas.width = Math.round(img.naturalWidth * scale)
    canvas.height = Math.round(img.naturalHeight * scale)
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = '#fff' // transparent PNGs get a white background instead of black
    ctx.fillRect(0, 0, canvas.width, canvas.height)
    ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
    return await new Promise<Blob>((resolve, reject) =>
      canvas.toBlob((b) => (b ? resolve(b) : reject(new Error('The image could not be prepared.'))), 'image/jpeg', 0.86),
    )
  } finally {
    URL.revokeObjectURL(url)
  }
}

export function Transcript() {
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [f, setF] = useState<Fields>(loadDraft)
  const [photos, setPhotos] = useState<Photo[]>([])
  const [reading, setReading] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [elapsed, setElapsed] = useState(0)
  const fileInput = useRef<HTMLInputElement>(null)
  const photoInput = useRef<HTMLInputElement>(null)

  useEffect(() => saveDraft(f), [f])
  const set = <K extends keyof Fields>(k: K, v: Fields[K]) => setF((cur) => ({ ...cur, [k]: v }))

  const chars = f.transcript.trim().length
  const words = f.transcript.trim() ? f.transcript.trim().split(/\s+/).length : 0
  const minutes = Math.max(1, Math.round(words / WORDS_PER_MINUTE))
  const overLimit = chars > MAX_CHARS
  const uploading = photos.some((p) => p.status === 'uploading')
  const failedPhotos = photos.filter((p) => p.status === 'error').length

  const blocker =
    chars < MIN_CHARS
      ? chars === 0
        ? 'Paste a transcript or open a file to start.'
        : `The transcript needs at least ${MIN_CHARS} characters (it has ${chars}).`
      : overLimit
        ? `The transcript is over the ${MAX_CHARS.toLocaleString()}-character limit. Trim it to the part you want covered.`
        : uploading
          ? 'Wait for the photos to finish uploading.'
          : failedPhotos
            ? 'Remove or retry the photos that failed to upload.'
            : null

  const generate = useMutation({
    mutationFn: () =>
      api.draftFromTranscript({
        transcript: f.transcript,
        title: f.title || null,
        organization: f.organization || null,
        event_date: f.event_date || null,
        location: f.location || null,
        instructions: f.instructions || null,
        tone: f.tone,
        photos: photos.filter((p) => p.uploadId).map((p) => ({ upload_id: p.uploadId!, caption: p.caption || null, credit: p.credit || null })),
      }),
    onSuccess: (article) => {
      clearDraft()
      toast.success('Draft ready for review', { description: article.headline })
      navigate(`/review/${article.id}`)
    },
  })

  useEffect(() => {
    if (!generate.isPending) return
    setElapsed(0)
    const started = Date.now()
    const t = window.setInterval(() => setElapsed(Math.floor((Date.now() - started) / 1000)), 1000)
    return () => window.clearInterval(t)
  }, [generate.isPending])

  async function readTranscriptFile(file: File) {
    const name = file.name.toLowerCase()
    setReading(true)
    try {
      let text: string
      if (name.endsWith('.docx')) {
        if (file.size > 15 * 1024 * 1024) throw new Error('That Word file is over 15 MB.')
        text = (await api.transcriptFromDocx(file.name, await toBase64(file))).text
      } else if (TEXT_EXT.some((e) => name.endsWith(e)) || file.type.startsWith('text/')) {
        if (file.size > 3 * 1024 * 1024) throw new Error('That file is over 3 MB, which is far more than one transcript.')
        text = await file.text()
      } else {
        throw new Error('Use a .txt, .vtt, .srt, .md or .docx file, or paste the text.')
      }
      if (f.transcript.trim()) {
        const ok = await confirm({ title: 'Replace the current transcript?', body: `The text from ${file.name} will replace what is in the box now.`, confirmLabel: 'Replace' })
        if (!ok) return
      }
      set('transcript', text)
      if (!f.title) set('title', file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' '))
      toast.success(`Loaded ${file.name}`)
    } catch (e) {
      toast.error("Couldn't read that file", { description: (e as Error).message })
    } finally {
      setReading(false)
    }
  }

  async function uploadPhoto(p: Photo) {
    setPhotos((cur) => cur.map((x) => (x.key === p.key ? { ...x, status: 'uploading', error: undefined } : x)))
    try {
      const blob = await prepareImage(p.file)
      if (blob.size > 6 * 1024 * 1024) throw new Error('Still over 6 MB after resizing. Try a smaller photo.')
      const up = await api.uploadImage(p.name, await toBase64(blob))
      setPhotos((cur) => cur.map((x) => (x.key === p.key ? { ...x, status: 'ready', uploadId: up.id } : x)))
    } catch (e) {
      setPhotos((cur) => cur.map((x) => (x.key === p.key ? { ...x, status: 'error', error: (e as Error).message } : x)))
    }
  }

  function addPhotos(files: FileList | File[]) {
    const images = Array.from(files).filter((file) => file.type.startsWith('image/'))
    const room = MAX_PHOTOS - photos.length
    if (!images.length) return toast.error('Only image files can be attached as photos.')
    if (images.length > room) toast.message(`Only ${MAX_PHOTOS} photos per story`, { description: room ? `Added the first ${room}.` : 'Remove one to add another.' })
    const added = images.slice(0, Math.max(0, room)).map<Photo>((file) => ({
      key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
      name: file.name,
      preview: URL.createObjectURL(file),
      status: 'uploading',
      caption: '',
      credit: '',
      file,
    }))
    setPhotos((cur) => [...cur, ...added])
    added.forEach(uploadPhoto)
  }

  function removePhoto(key: string) {
    setPhotos((cur) => {
      const p = cur.find((x) => x.key === key)
      if (p) URL.revokeObjectURL(p.preview)
      return cur.filter((x) => x.key !== key)
    })
  }

  const makeLead = (key: string) => setPhotos((cur) => [...cur.filter((x) => x.key === key), ...cur.filter((x) => x.key !== key)])
  const patchPhoto = (key: string, patch: Partial<Photo>) => setPhotos((cur) => cur.map((x) => (x.key === key ? { ...x, ...patch } : x)))

  function onDrop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    const files = Array.from(e.dataTransfer.files)
    const imgs = files.filter((x) => x.type.startsWith('image/'))
    const doc = files.find((x) => !x.type.startsWith('image/'))
    if (imgs.length) addPhotos(imgs)
    if (doc) readTranscriptFile(doc)
  }

  async function startOver() {
    const ok = await confirm({ title: 'Clear everything on this page?', body: 'The transcript, details, instructions and photos will be removed.', confirmLabel: 'Clear', tone: 'danger' })
    if (!ok) return
    photos.forEach((p) => URL.revokeObjectURL(p.preview))
    setPhotos([])
    setF(EMPTY)
    clearDraft()
    generate.reset()
  }

  const busy = generate.isPending
  const step = STEPS.filter((s) => elapsed >= s.after).length - 1

  return (
    <div>
      <PageHeader
        eyebrow="From transcript"
        title="Turn a meeting into a story"
        actions={
          (chars > 0 || photos.length > 0) && !busy ? (
            <Button
              variant="ghost"
              icon={<Trash2 className="size-4" />}
              tip={{ title: 'Start over', description: 'Clear the transcript, event details, instructions, and attached photos.' }}
              onClick={startOver}
            >
              Start over
            </Button>
          ) : undefined
        }
      >
        Paste the transcript of a meeting, briefing, panel or program. Add photos and instructions if you like. The AI
        writes an original, ready-to-review news story from what was actually said.
      </PageHeader>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="space-y-6">
          <Card className="p-4 sm:p-5">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <ScrollText className="size-4 text-accent" />
              <h2 className="text-base font-semibold">Transcript</h2>
              <span className="text-xs text-faint">required</span>
              <div className="ml-auto flex gap-2">
                <input
                  ref={fileInput}
                  type="file"
                  accept=".txt,.md,.vtt,.srt,.docx,text/plain"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) readTranscriptFile(file)
                    e.target.value = ''
                  }}
                />
                <Button
                  size="sm"
                  icon={<FileUp className="size-4" />}
                  loading={reading}
                  disabled={busy}
                  tip={{ title: 'Open transcript file', description: 'Load text from a .txt, .md, .vtt, .srt, or Word .docx file.' }}
                  disabledReason={busy ? 'Wait for the current draft to finish.' : undefined}
                  onClick={() => fileInput.current?.click()}
                >
                  Open file
                </Button>
              </div>
            </div>
            <div
              onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
              className={clsx('relative rounded-lg transition-shadow', dragging && 'ring-2 ring-accent')}
            >
              <Textarea
                value={f.transcript}
                onChange={(e) => set('transcript', e.target.value)}
                disabled={busy}
                placeholder={'Paste the transcript here, or drop a .txt, .vtt, .srt or .docx file.\n\nSpeaker names help the AI attribute quotes correctly, e.g.\nJane Doe (TEDCO): We are opening a new fund…'}
                className="min-h-[380px] resize-y font-mono text-[13px]"
                aria-describedby="transcript-meter"
              />
              {dragging && (
                <div className="pointer-events-none absolute inset-0 grid place-items-center rounded-lg bg-accent/10 text-sm font-medium text-accent">
                  Drop a transcript file or photos
                </div>
              )}
            </div>
            <Meter chars={chars} words={words} minutes={minutes} />
          </Card>

          <Card className="p-4 sm:p-5">
            <h2 className="text-base font-semibold">Event details <span className="text-xs font-normal text-faint">optional</span></h2>
            <p className="mt-1 text-sm text-muted">These are treated as facts, so the story can name the event correctly. Leave blank anything you're unsure of.</p>
            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <Field label="Meeting or program name">
                <Input value={f.title} onChange={(e) => set('title', e.target.value)} disabled={busy} placeholder="TEDCO Western Maryland Briefing" maxLength={200} />
              </Field>
              <Field label="Host organization">
                <Input value={f.organization} onChange={(e) => set('organization', e.target.value)} disabled={busy} placeholder="TEDCO" maxLength={200} />
              </Field>
              <Field label="Date">
                <Input type="date" value={f.event_date} onChange={(e) => set('event_date', e.target.value)} disabled={busy} />
              </Field>
              <Field label="Location">
                <Input value={f.location} onChange={(e) => set('location', e.target.value)} disabled={busy} placeholder="Cumberland, Md., or online" maxLength={200} />
              </Field>
            </div>
          </Card>
        </div>

        <div className="space-y-6 xl:sticky xl:top-20 xl:self-start">
          <Card className="p-4 sm:p-5">
            <h2 className="text-base font-semibold">Instructions <span className="text-xs font-normal text-faint">optional</span></h2>
            <div className="mt-3 space-y-4">
              <Field label="Style">
                <Select
                  value={f.tone}
                  onChange={(e) => set('tone', e.target.value as Tone)}
                  disabled={busy}
                  tip={{ title: 'Story style', description: 'Select the format and length for the AI draft.' }}
                >
                  <option value="neutral">Neutral news story</option>
                  <option value="explanatory">Explainer (why it matters)</option>
                  <option value="brief">Brief (250–350 words)</option>
                  <option value="detailed">Detailed (600–800 words)</option>
                </Select>
              </Field>
              <Field label="Note to the writer" hint="Angle, audience, what to include or leave out. The AI won't add facts that aren't in the transcript.">
                <Textarea
                  value={f.instructions}
                  onChange={(e) => set('instructions', e.target.value)}
                  disabled={busy}
                  rows={4}
                  maxLength={1500}
                  placeholder="e.g. Focus on the new grant program and who can apply."
                />
              </Field>
              <div className="flex flex-wrap gap-1.5">
                {SUGGESTIONS.map((s) => {
                  const alreadyAdded = f.instructions.includes(s)
                  return (
                    <Tip
                      key={s}
                      disabled={busy || alreadyAdded}
                      tip={{
                        title: 'Add instruction',
                        description: `Append "${s}" to your note to the writer.`,
                        disabledReason: alreadyAdded ? 'Already included in your note.' : 'Wait for the current draft to finish.',
                      }}
                    >
                      <button
                        disabled={busy || alreadyAdded}
                        onClick={() => set('instructions', [f.instructions.trim(), s].filter(Boolean).join(' '))}
                        className="rounded-md border border-line-soft px-2 py-1 text-left text-xs text-muted transition-colors hover:border-accent/40 hover:text-accent disabled:cursor-default disabled:opacity-40"
                      >
                        + {s}
                      </button>
                    </Tip>
                  )
                })}
              </div>
            </div>
          </Card>

          <Card className="p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold">Photos <span className="text-xs font-normal text-faint">optional · up to {MAX_PHOTOS}</span></h2>
              <input
                ref={photoInput}
                type="file"
                accept="image/jpeg,image/png,image/webp,image/gif"
                multiple
                className="hidden"
                onChange={(e) => {
                  if (e.target.files) addPhotos(e.target.files)
                  e.target.value = ''
                }}
              />
            </div>
            <p className="mt-1 text-sm text-muted">Only add photos you have the right to publish. The first one becomes the lead photo.</p>
            <ul className="mt-3 space-y-3">
              {photos.map((p, i) => (
                <PhotoRow
                  key={p.key}
                  photo={p}
                  lead={i === 0}
                  disabled={busy}
                  onLead={() => makeLead(p.key)}
                  onRemove={() => removePhoto(p.key)}
                  onRetry={() => uploadPhoto(p)}
                  onChange={(patch) => patchPhoto(p.key, patch)}
                />
              ))}
            </ul>
            {photos.length < MAX_PHOTOS && (
              <Tip
                disabled={busy}
                block
                tip={{
                  title: 'Add photos',
                  description: `Choose or drop up to ${MAX_PHOTOS - photos.length} more photo${MAX_PHOTOS - photos.length === 1 ? '' : 's'} to include with the story.`,
                  disabledReason: 'Wait for the current draft to finish.',
                }}
              >
                <button
                  onClick={() => photoInput.current?.click()}
                  disabled={busy}
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => { e.preventDefault(); addPhotos(e.dataTransfer.files) }}
                  className="mt-3 flex w-full flex-col items-center gap-1 rounded-xl border border-dashed border-line px-4 py-5 text-sm text-muted transition-colors hover:border-accent/50 hover:text-accent disabled:opacity-50"
                >
                  <ImagePlus className="size-5" />
                  Add photos
                  <span className="text-xs text-faint">JPEG, PNG, WebP or GIF. Large photos are resized.</span>
                </button>
              </Tip>
            )}
          </Card>

          <Card className="p-4 sm:p-5">
            {busy ? (
              <Progress step={step} elapsed={elapsed} />
            ) : (
              <>
                <Button
                  variant="primary"
                  className="w-full"
                  icon={<WandSparkles className="size-4" />}
                  disabled={!!blocker}
                  tip={{
                    title: 'Write the story',
                    description: 'Extract speakers, facts, and quotes from the transcript and write an original news draft.',
                    effect: 'hero',
                  }}
                  disabledReason={blocker ?? undefined}
                  onClick={() => generate.mutate()}
                >
                  Write the story
                </Button>
                <p className={clsx('mt-2 text-center text-xs', blocker ? 'text-faint' : 'text-muted')}>
                  {blocker ?? 'Usually takes 30–90 seconds. The draft opens in Review, where you can edit it before publishing.'}
                </p>
                {generate.isError && (
                  <div role="alert" className="mt-4 rounded-xl border border-danger/30 bg-danger/5 p-3 text-sm">
                    <p className="flex items-center gap-2 font-medium text-danger"><CircleAlert className="size-4" /> The story wasn't written</p>
                    <p className="mt-1 text-muted">{(generate.error as Error).message}</p>
                    <p className="mt-1 text-xs text-faint">Your transcript and settings are still here. Try again, or shorten the transcript if it's very long.</p>
                  </div>
                )}
              </>
            )}
          </Card>
        </div>
      </div>
    </div>
  )
}

function Meter({ chars, words, minutes }: { chars: number; words: number; minutes: number }) {
  const pct = Math.min(100, (chars / MAX_CHARS) * 100)
  const over = chars > MAX_CHARS
  return (
    <div id="transcript-meter" className="mt-3">
      <div className="h-1.5 overflow-hidden rounded-full bg-panel-2">
        <div className={clsx('h-full rounded-full transition-all', over ? 'bg-danger' : pct > 85 ? 'bg-accent' : 'bg-success')} style={{ width: `${pct}%` }} />
      </div>
      <div className="mt-1.5 flex flex-wrap justify-between gap-2 font-mono text-[11px] text-faint">
        <span>{words.toLocaleString()} words{words > 0 ? ` · about ${minutes} min of talk` : ''}</span>
        <span className={clsx(over && 'text-danger')}>{chars.toLocaleString()} / {MAX_CHARS.toLocaleString()} characters</span>
      </div>
      <p className="mt-1 text-[11px] text-faint">Caption timestamps from .vtt and .srt files are removed before writing.</p>
    </div>
  )
}

function PhotoRow({
  photo, lead, disabled, onLead, onRemove, onRetry, onChange,
}: {
  photo: Photo
  lead: boolean
  disabled: boolean
  onLead: () => void
  onRemove: () => void
  onRetry: () => void
  onChange: (patch: Partial<Photo>) => void
}) {
  return (
    <li className={clsx('rounded-xl border p-3', photo.status === 'error' ? 'border-danger/40' : 'border-line-soft')}>
      <div className="flex gap-3">
        <div className="relative size-20 shrink-0 overflow-hidden rounded-lg bg-panel-2">
          <img src={photo.preview} alt="" className={clsx('size-full object-cover', photo.status === 'uploading' && 'opacity-50')} />
          {photo.status === 'uploading' && <LoaderCircle className="absolute inset-0 m-auto size-5 animate-spin text-ink" />}
          {lead && <span className="absolute left-1 top-1 rounded bg-accent px-1 font-mono text-[9px] uppercase text-on-accent">Lead</span>}
        </div>
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-center gap-1">
            <Tip tip={{ title: photo.name, description: 'Attached story photo.' }}>
              <span className="truncate text-xs text-muted">{photo.name}</span>
            </Tip>
            <div className="ml-auto flex shrink-0">
              {!lead && (
                <IconBtn label="Make this the lead photo" desc="Promote this photo to lead image position." onClick={onLead} disabled={disabled}><Star className="size-3.5" /></IconBtn>
              )}
              <IconBtn label="Remove photo" desc="Detach this photo from the transcript draft." onClick={onRemove} disabled={disabled}><X className="size-3.5" /></IconBtn>
            </div>
          </div>
          {photo.status === 'error' ? (
            <p className="text-xs text-danger">
              {photo.error}{' '}
              <Tip tip={{ title: 'Retry photo upload', description: 'Attempt to resize and upload this photo again.' }}>
                <button onClick={onRetry} className="underline hover:text-ink">Try again</button>
              </Tip>
            </p>
          ) : (
            <>
              <Input value={photo.caption} onChange={(e) => onChange({ caption: e.target.value })} disabled={disabled} placeholder="Caption (who or what is shown)" maxLength={300} className="h-8 text-xs" />
              <Input value={photo.credit} onChange={(e) => onChange({ credit: e.target.value })} disabled={disabled} placeholder="Photo credit, e.g. Courtesy of TEDCO" maxLength={200} className="h-8 text-xs" />
            </>
          )}
        </div>
      </div>
    </li>
  )
}

function IconBtn({ label, desc, onClick, disabled, children }: { label: string; desc: string; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <Tip disabled={disabled} tip={{ title: label, description: desc, disabledReason: 'Wait for the story generation to finish.' }}>
      <button aria-label={label} onClick={onClick} disabled={disabled} className="rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-ink disabled:opacity-40">
        {children}
      </button>
    </Tip>
  )
}

function Progress({ step, elapsed }: { step: number; elapsed: number }) {
  return (
    <div aria-live="polite">
      <Eyebrow>Writing · {elapsed}s</Eyebrow>
      <ol className="mt-3 space-y-2.5">
        {STEPS.map((s, i) => (
          <li key={s.label} className={clsx('flex items-center gap-2.5 text-sm', i > step ? 'text-faint' : i === step ? 'text-ink' : 'text-muted')}>
            {i < step ? <CircleCheck className="size-4 text-success" /> : i === step ? <LoaderCircle className="size-4 animate-spin text-accent" /> : <span className="size-4 rounded-full border border-line" />}
            {s.label}
          </li>
        ))}
      </ol>
      <p className="mt-3 text-xs text-faint">Long transcripts take longer. Keep this page open; the draft opens when it's ready.</p>
    </div>
  )
}
