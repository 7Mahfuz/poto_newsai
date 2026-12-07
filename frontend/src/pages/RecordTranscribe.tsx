import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  AudioLines,
  BookA,
  CircleAlert,
  CircleCheck,
  Copy,
  Download,
  FileAudio,
  FilePlus2,
  LoaderCircle,
  MessageSquareText,
  Mic,
  Newspaper,
  Pause,
  Play,
  Redo2,
  RotateCcw,
  Save,
  SkipForward,
  SpellCheck,
  Square,
  Trash2,
  Undo2,
  WandSparkles,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode, RefObject } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, Input, PageHeader, Select, Skeleton, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { ago, friendlyAiError, plural } from '../lib/format'
import * as rec from '../lib/recorder'
import type { Correction, RecordingOrigin, TranscriptEdit } from '../lib/types'

const DRAFT_KEY = 'newsai.record-draft'
const LANG_KEY = 'newsai.record-language'
const STORY_DRAFT_KEY = 'newsai.transcript-draft' // the From transcript page's saved form
const MAX_AI_CHARS = 72_000 // keep in step with backend/app/services/recordings.py MAX_TEXT_CHARS
const HISTORY_LIMIT = 30

const LANGUAGES: [string, string][] = [
  ['', 'Detect automatically'],
  ['en', 'English'],
  ['es', 'Spanish'],
  ['fr', 'French'],
  ['pt', 'Portuguese'],
  ['zh', 'Chinese'],
  ['ko', 'Korean'],
  ['vi', 'Vietnamese'],
  ['ar', 'Arabic'],
  ['hi', 'Hindi'],
  ['bn', 'Bengali'],
  ['am', 'Amharic'],
]

const ASK_IDEAS = [
  'Label each speaker (Speaker 1, Speaker 2…) and start a new line when the speaker changes.',
  'Split it into sections with a short heading for each topic.',
  'Turn it into a clean Q&A: questions in bold, answers below.',
  'Remove small talk and off-topic chatter, keep everything on the agenda.',
  'Translate it into English, keeping speaker labels.',
  'Add a 5-bullet summary at the top, then keep the full transcript below.',
]

type Draft = {
  id: number | null
  title: string
  text: string
  origin: RecordingOrigin
  duration: number | null
  saved: { title: string; text: string } | null
}
const EMPTY: Draft = { id: null, title: '', text: '', origin: 'typed', duration: null, saved: null }

function load<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw ? { ...fallback, ...JSON.parse(raw) } : fallback
  } catch {
    return fallback
  }
}
function store(key: string, value: unknown) {
  try {
    localStorage.setItem(key, typeof value === 'string' ? value : JSON.stringify(value))
  } catch {
    /* private mode or storage full: the page still works, it just won't remember */
  }
}

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`
const longDuration = (s: number | null) => (s == null ? '' : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`)
const countWords = (t: string) => (t.trim() ? t.trim().split(/\s+/).length : 0)

export function RecordTranscribe() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const recorder = rec.useRecorder()
  const [d, setD] = useState<Draft>(() => load(DRAFT_KEY, EMPTY))
  const [past, setPast] = useState<string[]>([])
  const [future, setFuture] = useState<string[]>([])
  const [ai, setAi] = useState<null | 'polish' | 'revise' | 'corrections'>(null)
  const [ask, setAsk] = useState('')
  const [lastChange, setLastChange] = useState<string | null>(null)
  const [language, setLanguage] = useState(() => {
    try {
      return localStorage.getItem(LANG_KEY) ?? ''
    } catch {
      return ''
    }
  })
  const [fixWrong, setFixWrong] = useState('')
  const editorRef = useRef<HTMLTextAreaElement>(null)
  const fixRightRef = useRef<HTMLInputElement>(null)

  useEffect(() => store(DRAFT_KEY, d), [d])
  useEffect(() => {
    store(LANG_KEY, language)
    rec.setLanguage(language || null)
  }, [language])

  const recording = recorder.status !== 'idle'
  const transcribing = recorder.parts.some((p) => p.status === 'waiting' || p.status === 'transcribing')
  const chars = d.text.trim().length
  const words = countWords(d.text)
  const dirty = chars > 0 && (!d.saved || d.saved.title !== d.title || d.saved.text !== d.text)

  // Finished parts arrive in order through the recorder's inbox. While the AI is rewriting the text they wait
  // there (or they'd be overwritten); they're also picked up when this page opens after recording elsewhere.
  useEffect(() => {
    if (ai) return
    const drain = () => {
      const items = rec.takeInbox()
      if (!items.length) return
      const added = items.map((i) => i.text).join('\n\n')
      const seconds = items.reduce((s, i) => s + (i.seconds ?? 0), 0)
      setD((cur) => ({
        ...cur,
        text: cur.text.trim() ? `${cur.text.trimEnd()}\n\n${added}` : added,
        origin: cur.text.trim() ? cur.origin : items[0].origin,
        duration: seconds ? (cur.duration ?? 0) + seconds : cur.duration,
      }))
      const fixed = items.flatMap((i) => i.corrections).reduce((s, c) => s + c.count, 0)
      if (fixed) toast.message(`Master corrections fixed ${plural(fixed, 'word')} in the new text`)
    }
    const unsubscribe = rec.subscribe(drain)
    queueMicrotask(drain)
    return unsubscribe
  }, [ai])

  // ---- text history (for AI changes, corrections and loading) ----
  function replaceText(next: string, note?: string) {
    setPast((p) => [...p.slice(-(HISTORY_LIMIT - 1)), d.text])
    setFuture([])
    setD((cur) => ({ ...cur, text: next }))
    if (note) setLastChange(note)
  }
  function undo() {
    const prev = past.at(-1)
    if (prev === undefined) return
    setPast((p) => p.slice(0, -1))
    setFuture((f) => [d.text, ...f])
    setD((cur) => ({ ...cur, text: prev }))
    setLastChange(null)
  }
  // The toast's Undo button is pressed after later renders, so it must call the latest undo().
  const undoRef = useRef(undo)
  useEffect(() => {
    undoRef.current = undo
  })

  function redo() {
    const next = future[0]
    if (next === undefined) return
    setFuture((f) => f.slice(1))
    setPast((p) => [...p, d.text])
    setD((cur) => ({ ...cur, text: next }))
  }

  // ---- AI ----
  const aiBlocker =
    chars === 0
      ? 'Record, upload or type a transcript first.'
      : chars > MAX_AI_CHARS
        ? `The AI works on up to ${MAX_AI_CHARS.toLocaleString()} characters at a time (this has ${chars.toLocaleString()}). Save it and split it in two.`
        : ai
          ? 'Wait for the current AI change to finish.'
          : null

  async function runAi(kind: 'polish' | 'revise' | 'corrections', call: () => Promise<TranscriptEdit>, failTitle: string) {
    setAi(kind)
    try {
      const res = await call()
      if (res.text === d.text) {
        toast.message('No changes needed', { description: res.summary_of_changes })
        return true
      }
      replaceText(res.text, res.summary_of_changes)
      const fixed = res.corrections.reduce((s, c) => s + c.count, 0)
      toast.success(res.summary_of_changes, {
        description: kind !== 'corrections' && fixed ? `Master corrections also fixed ${plural(fixed, 'word')}.` : undefined,
        action: { label: 'Undo', onClick: () => undoRef.current() },
      })
      return true
    } catch (e) {
      toast.error(failTitle, { description: friendlyAiError((e as Error).message) })
      return false
    } finally {
      setAi(null)
    }
  }

  const polish = () => runAi('polish', () => api.polishTranscript(d.text), "The transcript wasn't polished")
  const applyCorrections = () => runAi('corrections', () => api.applyCorrections(d.text), "Corrections weren't applied")
  async function revise() {
    const instruction = ask.trim()
    if (!instruction) return
    if (await runAi('revise', () => api.reviseTranscript(d.text, instruction), "The AI didn't make that change")) setAsk('')
  }

  // ---- saving ----
  const save = useMutation({
    mutationFn: async () => {
      const body = { title: d.title, body: d.text, duration_seconds: d.duration }
      return d.id ? api.updateRecording(d.id, body) : api.createRecording({ ...body, origin: d.origin })
    },
    onSuccess: (r) => {
      setD((cur) => ({ ...cur, id: r.id, title: r.title, saved: { title: r.title, text: cur.text } }))
      qc.invalidateQueries({ queryKey: ['recordings'] })
    },
    onError: (e: Error) => toast.error("The transcript wasn't saved", { description: e.message }),
  })

  function resetEditor() {
    rec.clearParts()
    setD(EMPTY)
    setPast([])
    setFuture([])
    setAsk('')
    setLastChange(null)
  }

  async function saveAndNew() {
    try {
      await save.mutateAsync()
    } catch {
      return // the error toast already explains it; keep the text
    }
    resetEditor()
    toast.success('Saved. Ready for a new transcript.')
  }

  async function saveOnly() {
    try {
      await save.mutateAsync()
      toast.success(d.id ? 'Changes saved' : 'Transcript saved', { description: 'Find it under Saved transcripts.' })
    } catch {
      /* toast shown by onError */
    }
  }

  /** Ask before throwing away unsaved work. Resolves true when it's fine to continue. */
  async function okToLeave(action: string): Promise<boolean> {
    if (!dirty) return true
    return confirm({
      title: `${action}?`,
      body: 'This transcript has changes that are not saved. They will be lost.',
      confirmLabel: 'Discard changes',
      tone: 'danger',
    })
  }

  async function startNew() {
    if (await okToLeave('Start a new transcript')) resetEditor()
  }

  async function openSaved(id: number) {
    if (id === d.id && !dirty) return
    if (!(await okToLeave('Open another transcript'))) return
    try {
      const r = await api.recording(id)
      rec.clearParts()
      setD({ id: r.id, title: r.title, text: r.body, origin: r.origin, duration: r.duration_seconds, saved: { title: r.title, text: r.body } })
      setPast([])
      setFuture([])
      setLastChange(null)
    } catch (e) {
      toast.error("Couldn't open that transcript", { description: (e as Error).message })
      qc.invalidateQueries({ queryKey: ['recordings'] })
    }
  }

  async function removeSaved(id: number, title: string) {
    const ok = await confirm({
      title: 'Delete this saved transcript?',
      body: `"${title}" will be deleted for everyone. This can't be undone.`,
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (!ok) return
    try {
      await api.deleteRecording(id)
      qc.invalidateQueries({ queryKey: ['recordings'] })
      if (id === d.id) {
        setD((cur) => ({ ...cur, id: null, saved: null }))
        toast.success('Deleted', { description: 'The text is still in the editor; save it again if you change your mind.' })
      } else toast.success('Deleted')
    } catch (e) {
      toast.error("Couldn't delete it", { description: (e as Error).message })
    }
  }

  // ---- other actions ----
  async function copy() {
    try {
      await navigator.clipboard.writeText(d.text)
      toast.success('Transcript copied')
    } catch {
      toast.error("Couldn't copy", { description: 'Select the text and press Ctrl+C instead.' })
    }
  }

  function download() {
    const name = (d.title.trim() || 'transcript').replace(/[^\w\- ]+/g, '').trim().replace(/\s+/g, '-').slice(0, 80) || 'transcript'
    const url = URL.createObjectURL(new Blob([d.title ? `${d.title}\n\n${d.text}` : d.text], { type: 'text/plain;charset=utf-8' }))
    const a = Object.assign(document.createElement('a'), { href: url, download: `${name}.txt` })
    a.click()
    URL.revokeObjectURL(url)
  }

  async function useInStory() {
    const existing = load<{ transcript?: string }>(STORY_DRAFT_KEY, {})
    if (existing.transcript?.trim() && existing.transcript.trim() !== d.text.trim()) {
      const ok = await confirm({
        title: 'Replace the transcript on From transcript?',
        body: 'That page already has a different transcript in it. It will be replaced by this one; its event details and instructions stay.',
        confirmLabel: 'Replace',
      })
      if (!ok) return
    }
    store(STORY_DRAFT_KEY, { ...existing, transcript: d.text, title: (existing as { title?: string }).title || d.title })
    navigate('/write')
  }

  /** "Fix a word": take the word selected in the editor into the master correction form. */
  function fixSelection() {
    const el = editorRef.current
    const picked = el ? el.value.slice(el.selectionStart, el.selectionEnd).trim() : ''
    if (!picked) {
      toast.message('Select the misheard word first', { description: 'Highlight it in the transcript, then press Fix a word.' })
      editorRef.current?.focus()
      return
    }
    setFixWrong(picked.slice(0, 120))
    window.setTimeout(() => fixRightRef.current?.focus(), 0)
  }

  const editLocked = Boolean(ai)

  return (
    <div>
      <PageHeader
        eyebrow="Record & transcribe"
        title="Record it, get a clean transcript"
        actions={
          <Button
            icon={<FilePlus2 className="size-4" />}
            disabled={recording || transcribing || ai !== null || (chars === 0 && !d.id && !d.title)}
            disabledReason={
              recording
                ? 'Stop the recording first.'
                : transcribing
                  ? 'Wait for the recording to finish transcribing.'
                  : ai
                    ? 'Wait for the AI change to finish.'
                    : 'The editor is already empty.'
            }
            tip={{ title: 'New transcript', description: 'Clear the editor to record or write another transcript. Saved transcripts stay in the list.' }}
            onClick={startNew}
          >
            New transcript
          </Button>
        }
      >
        Record a meeting or interview right here, or upload audio. Long recordings are transcribed in 5-minute parts as you go.
        Polish the text, ask the AI for any change in your own words, save it, and turn it into a story.
      </PageHeader>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-6">
          <RecorderCard language={language} setLanguage={setLanguage} />

          <Card className="p-4 sm:p-5">
            <div className="flex flex-wrap items-center gap-2">
              <AudioLines className="size-4 text-accent" />
              <h2 className="text-base font-semibold">Transcript</h2>
              <SaveState dirty={dirty} saved={Boolean(d.saved)} saving={save.isPending} empty={chars === 0} />
            </div>
            <Input
              value={d.title}
              onChange={(e) => setD((cur) => ({ ...cur, title: e.target.value }))}
              placeholder="Title, e.g. Frederick County Council · Dec 2 work session"
              maxLength={300}
              className="mt-3"
              aria-label="Transcript title"
            />

            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              <Button
                size="sm"
                variant="primary"
                icon={<WandSparkles className="size-4" />}
                loading={ai === 'polish'}
                disabled={!!aiBlocker}
                disabledReason={aiBlocker ?? undefined}
                tip={{ title: 'Polish', description: 'Fix punctuation and misheard words, remove filler (um, uh), and split into readable paragraphs. Every statement is kept.', effect: 'ai' }}
                onClick={polish}
              >
                Polish
              </Button>
              <Button
                size="sm"
                icon={<SpellCheck className="size-4" />}
                loading={ai === 'corrections'}
                disabled={!!aiBlocker}
                disabledReason={aiBlocker ?? undefined}
                tip={{ title: 'Apply master corrections', description: 'Replace every misheard word on your master list with its correct spelling. Instant, no AI.' }}
                onClick={applyCorrections}
              >
                Apply corrections
              </Button>
              <Button
                size="sm"
                icon={<BookA className="size-4" />}
                disabled={chars === 0 || editLocked}
                disabledReason={chars === 0 ? 'There is no text to pick a word from yet.' : 'Wait for the AI change to finish.'}
                tip={{ title: 'Fix a word everywhere', description: 'Select a misheard word in the transcript, then press this to add it to the master corrections list.' }}
                onMouseDown={(e) => e.preventDefault() /* keep the editor's selection */}
                onClick={fixSelection}
              >
                Fix a word
              </Button>
              <span className="mx-1 h-5 w-px bg-line-soft" />
              <IconAction label="Undo" desc="Go back to the text before the last AI change or correction." disabled={!past.length || editLocked} reason={editLocked ? 'Wait for the AI change to finish.' : 'Nothing to undo yet.'} onClick={undo}>
                <Undo2 className="size-4" />
              </IconAction>
              <IconAction label="Redo" desc="Put back the change you just undid." disabled={!future.length || editLocked} reason={editLocked ? 'Wait for the AI change to finish.' : 'Nothing to redo.'} onClick={redo}>
                <Redo2 className="size-4" />
              </IconAction>
              <IconAction label="Copy" desc="Copy the whole transcript to the clipboard." disabled={chars === 0} reason="There is no text to copy yet." onClick={copy}>
                <Copy className="size-4" />
              </IconAction>
              <IconAction label="Download .txt" desc="Save the transcript as a plain text file." disabled={chars === 0} reason="There is no text to download yet." onClick={download}>
                <Download className="size-4" />
              </IconAction>
            </div>

            <div className="relative mt-3">
              <Textarea
                ref={editorRef}
                value={d.text}
                onChange={(e) => setD((cur) => ({ ...cur, text: e.target.value }))}
                readOnly={editLocked}
                placeholder={'Press Record above, upload an audio file, or paste or type a transcript here.\n\nTip: select a word the transcription keeps getting wrong and press "Fix a word" to correct it everywhere, now and in future recordings.'}
                className={clsx('min-h-[420px] resize-y text-[0.875rem] leading-relaxed', editLocked && 'opacity-60')}
                aria-describedby="record-meter"
              />
              {editLocked && (
                <div className="pointer-events-none absolute inset-0 grid place-items-center">
                  <span className="flex items-center gap-2 rounded-full border border-line bg-panel px-3 py-1.5 text-sm text-muted shadow">
                    <LoaderCircle className="size-4 animate-spin text-accent" />
                    {ai === 'polish' ? 'Polishing… long transcripts take a minute' : ai === 'revise' ? 'Making your change…' : 'Applying corrections…'}
                  </span>
                </div>
              )}
            </div>
            <div id="record-meter" className="mt-1.5 flex flex-wrap justify-between gap-2 font-mono text-[0.6875rem] text-faint">
              <span>
                {words.toLocaleString()} words{d.duration ? ` · ${longDuration(d.duration)} of audio` : ''}
              </span>
              <span className={clsx(chars > MAX_AI_CHARS && 'text-danger')}>{chars.toLocaleString()} characters</span>
            </div>
            {lastChange && (
              <p className="mt-2 flex items-start gap-1.5 rounded-lg bg-accent/5 px-2.5 py-1.5 text-xs text-muted">
                <CircleCheck className="mt-px size-3.5 shrink-0 text-success" />
                <span>
                  Last change: {lastChange}{' '}
                  <button onClick={undo} className="underline hover:text-ink">Undo</button>
                </span>
              </p>
            )}

            <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line-soft pt-4">
              <Button
                variant="primary"
                icon={<Save className="size-4" />}
                loading={save.isPending}
                disabled={chars === 0 || !dirty || editLocked}
                disabledReason={chars === 0 ? 'There is nothing to save yet.' : editLocked ? 'Wait for the AI change to finish.' : 'All changes are saved.'}
                tip={{ title: d.id ? 'Save changes' : 'Save transcript', description: 'Keep it in Saved transcripts, where anyone on the desk can open it later.' }}
                onClick={saveOnly}
              >
                {d.id ? 'Save changes' : 'Save'}
              </Button>
              <Button
                icon={<FilePlus2 className="size-4" />}
                disabled={chars === 0 || editLocked || recording || transcribing || save.isPending}
                disabledReason={
                  chars === 0 ? 'There is nothing to save yet.' : recording ? 'Stop the recording first.' : transcribing ? 'Wait for the recording to finish transcribing.' : 'Wait for the current action to finish.'
                }
                tip={{ title: 'Save & start new', description: 'Save this transcript, then clear the editor for the next one.' }}
                onClick={dirty ? saveAndNew : resetEditor}
              >
                {dirty ? 'Save & new' : 'Start new'}
              </Button>
              <Button
                variant="ghost"
                className="ml-auto"
                icon={<Newspaper className="size-4" />}
                disabled={chars === 0 || editLocked}
                disabledReason={chars === 0 ? 'Record or write a transcript first.' : 'Wait for the AI change to finish.'}
                tip={{ title: 'Write a story from this', description: 'Open From transcript with this text filled in, to add event details and photos and write a news draft.' }}
                onClick={useInStory}
              >
                Write a story
              </Button>
            </div>
          </Card>

          <Card className="p-4 sm:p-5">
            <div className="flex items-center gap-2">
              <MessageSquareText className="size-4 text-accent" />
              <h2 className="text-base font-semibold">Ask the AI to change it</h2>
            </div>
            <p className="mt-1 text-sm text-muted">Say what you want in your own words. The AI changes only that, never invents what wasn't said, and you can undo it.</p>
            <Textarea
              value={ask}
              onChange={(e) => setAsk(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && ask.trim() && !aiBlocker) {
                  e.preventDefault()
                  revise()
                }
              }}
              disabled={editLocked}
              rows={3}
              maxLength={1500}
              placeholder={'e.g. "The second speaker is the mayor, label her by name" or "Remove everything before the meeting is called to order"'}
              className="mt-3"
              aria-label="What should the AI change?"
            />
            <div className="mt-2 flex flex-wrap gap-1.5">
              {ASK_IDEAS.map((idea) => (
                <button
                  key={idea}
                  disabled={editLocked}
                  onClick={() => setAsk(idea)}
                  className="rounded-md border border-line-soft px-2 py-1 text-left text-xs text-muted transition-colors hover:border-accent/40 hover:text-accent disabled:opacity-40"
                >
                  {idea}
                </button>
              ))}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                icon={<WandSparkles className="size-4" />}
                loading={ai === 'revise'}
                disabled={!!aiBlocker || !ask.trim()}
                disabledReason={aiBlocker ?? 'Write what you want changed, or pick an idea above.'}
                tip={{ title: 'Make this change', description: 'Send your instruction and the transcript to the AI. Shortcut: Ctrl+Enter.', effect: 'ai' }}
                onClick={revise}
              >
                Make this change
              </Button>
              <span className="text-xs text-faint">Ctrl+Enter also works</span>
            </div>
          </Card>
        </div>

        <div className="space-y-6 xl:sticky xl:top-20 xl:self-start">
          <SavedList currentId={d.id} onOpen={openSaved} onDelete={removeSaved} disabled={recording || transcribing || editLocked} />
          <CorrectionsCard
            wrong={fixWrong}
            setWrong={setFixWrong}
            rightRef={fixRightRef}
            text={d.text}
            onApplyToText={applyCorrections}
            aiBusy={Boolean(ai)}
          />
        </div>
      </div>
    </div>
  )
}

// ---- recorder --------------------------------------------------------------------------------------------

function RecorderCard({ language, setLanguage }: { language: string; setLanguage: (v: string) => void }) {
  const r = rec.useRecorder()
  const unsupported = useMemo(() => rec.recordingUnsupported(), [])
  const fileInput = useRef<HTMLInputElement>(null)
  const live = r.status === 'recording' || r.status === 'paused'

  async function onFiles(files: FileList | null) {
    for (const file of Array.from(files ?? [])) {
      const err = await rec.addFile(file)
      if (err) toast.error("That file wasn't added", { description: err })
    }
  }

  return (
    <Card className="p-4 sm:p-5">
      <div className="flex flex-wrap items-center gap-4">
        {r.status === 'idle' || r.status === 'starting' ? (
          <Tip
            disabled={Boolean(unsupported) || r.status === 'starting'}
            tip={{
              title: 'Start recording',
              description: 'Records from your microphone. Text appears in the transcript every 5 minutes, and when you stop.',
              disabledReason: unsupported ?? 'Waiting for microphone permission…',
              effect: 'hero',
            }}
          >
            <button
              onClick={() => rec.start()}
              disabled={Boolean(unsupported) || r.status === 'starting'}
              aria-label="Start recording"
              className="grid size-16 place-items-center rounded-full bg-danger text-white shadow-[0_10px_30px_-12px_var(--c-danger)] transition-transform hover:scale-105 active:scale-95 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {r.status === 'starting' ? <LoaderCircle className="size-7 animate-spin" /> : <Mic className="size-7" />}
            </button>
          </Tip>
        ) : (
          <div className="flex items-center gap-2">
            <Tip tip={{ title: 'Stop recording', description: 'Finish the recording. The last part is transcribed and added to the text.' }}>
              <button onClick={() => rec.stop()} aria-label="Stop recording" className="grid size-16 place-items-center rounded-full bg-danger text-white transition-transform hover:scale-105 active:scale-95">
                <Square className="size-6 fill-current" />
              </button>
            </Tip>
            <Tip tip={{ title: r.status === 'paused' ? 'Resume' : 'Pause', description: r.status === 'paused' ? 'Continue recording into the same part.' : 'Pause without ending the recording. Nothing is recorded while paused.' }}>
              <button
                onClick={() => (r.status === 'paused' ? rec.resume() : rec.pause())}
                aria-label={r.status === 'paused' ? 'Resume recording' : 'Pause recording'}
                className="grid size-11 place-items-center rounded-full border border-line bg-panel text-ink hover:bg-panel-2"
              >
                {r.status === 'paused' ? <Play className="size-5" /> : <Pause className="size-5" />}
              </button>
            </Tip>
          </div>
        )}

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            {live && <span className={clsx('size-2.5 rounded-full bg-danger', r.status === 'recording' && 'animate-pulse')} />}
            <Eyebrow>{r.status === 'recording' ? 'Recording' : r.status === 'paused' ? 'Paused' : r.status === 'starting' ? 'Starting microphone…' : 'Ready to record'}</Eyebrow>
          </div>
          <Clock />
          {live ? <LevelMeter /> : <p className="mt-1 text-xs text-faint">{unsupported ?? 'Allow microphone access when your browser asks. Keep this tab open while recording.'}</p>}
        </div>

        <div className="flex flex-col gap-2 sm:items-end">
          <label className="flex items-center gap-2 text-xs text-muted">
            Language
            <Select
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              className="h-8 w-44 text-xs"
              tip={{ title: 'Spoken language', description: 'Setting it helps with short or noisy recordings. Applies to the next part transcribed.' }}
            >
              {LANGUAGES.map(([v, l]) => (
                <option key={v} value={v}>{l}</option>
              ))}
            </Select>
          </label>
          <input
            ref={fileInput}
            type="file"
            accept="audio/*,.mp3,.m4a,.wav,.webm,.ogg,.opus,.flac,.aac"
            multiple
            className="hidden"
            onChange={(e) => {
              onFiles(e.target.files)
              e.target.value = ''
            }}
          />
          <Button
            size="sm"
            icon={<FileAudio className="size-4" />}
            tip={{ title: 'Upload audio', description: `Transcribe an existing recording (MP3, M4A, WAV, WebM, OGG or FLAC, up to ${rec.MAX_UPLOAD_MB} MB each). The text is added to the end of the transcript.` }}
            onClick={() => fileInput.current?.click()}
          >
            Upload audio
          </Button>
        </div>
      </div>

      {r.micError && (
        <div role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-danger/30 bg-danger/5 p-3 text-sm">
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
          <p className="flex-1 text-muted">{r.micError}</p>
          <button aria-label="Dismiss" onClick={rec.dismissMicError} className="text-faint hover:text-ink">
            <X className="size-4" />
          </button>
        </div>
      )}

      {r.parts.length > 0 && (
        <ul className="mt-4 space-y-1.5 border-t border-line-soft pt-3">
          {r.parts.map((p) => (
            <PartRow key={p.n} part={p} />
          ))}
        </ul>
      )}
    </Card>
  )
}

function Clock() {
  const ms = rec.useRecorderClock()
  return <div className="display mt-0.5 font-mono text-3xl tabular-nums">{mmss(ms / 1000)}</div>
}

/** Input level, drawn straight to the DOM so the page doesn't re-render 60 times a second. */
function LevelMeter() {
  const bar = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let raf = 0
    let smooth = 0
    const loop = () => {
      smooth = Math.max(rec.level(), smooth * 0.85)
      if (bar.current) bar.current.style.transform = `scaleX(${smooth.toFixed(3)})`
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)
    return () => cancelAnimationFrame(raf)
  }, [])
  return (
    <div className="mt-2 h-1.5 w-full max-w-xs overflow-hidden rounded-full bg-panel-2" aria-hidden>
      <div ref={bar} className="h-full origin-left rounded-full bg-success transition-transform duration-75" style={{ transform: 'scaleX(0)' }} />
    </div>
  )
}

function PartRow({ part }: { part: rec.Part }) {
  const [playing, setPlaying] = useState(false)
  const ext = part.blob.type.includes('mp4') ? 'm4a' : part.blob.type.includes('ogg') ? 'ogg' : 'webm'
  const downloadName = part.origin === 'upload' ? part.label : `recording-part-${part.n}.${ext}`
  return (
    <li className="text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="w-5 shrink-0">
          {part.status === 'done' ? (
            <CircleCheck className="size-4 text-success" />
          ) : part.status === 'transcribing' ? (
            <LoaderCircle className="size-4 animate-spin text-accent" />
          ) : part.status === 'error' ? (
            <CircleAlert className="size-4 text-danger" />
          ) : part.status === 'skipped' ? (
            <SkipForward className="size-4 text-faint" />
          ) : (
            <span className="block size-3.5 rounded-full border border-line" />
          )}
        </span>
        <span className="min-w-0 truncate font-medium">{part.label}</span>
        <span className="font-mono text-[0.6875rem] text-faint">{part.seconds != null ? mmss(part.seconds) : ''}</span>
        <span className="text-xs text-muted">
          {part.status === 'done'
            ? `${plural(part.words ?? 0, 'word')} added`
            : part.status === 'transcribing'
              ? 'Transcribing…'
              : part.status === 'waiting'
                ? 'Waiting its turn'
                : part.status === 'skipped'
                  ? 'Skipped'
                  : "Couldn't transcribe"}
        </span>
        <span className="ml-auto flex items-center gap-0.5">
          {part.status === 'error' && (
            <>
              <IconAction label="Try again" desc="Send this part for transcription again." onClick={() => rec.retryPart(part.n)}>
                <RotateCcw className="size-3.5" />
              </IconAction>
              <IconAction label="Skip this part" desc="Continue with the next parts. This part's audio stays available to download." onClick={() => rec.skipPart(part.n)}>
                <SkipForward className="size-3.5" />
              </IconAction>
            </>
          )}
          <IconAction label={playing ? 'Hide player' : 'Listen'} desc="Play this part of the audio, to check what was said." onClick={() => setPlaying((v) => !v)}>
            <Play className="size-3.5" />
          </IconAction>
          <Tip tip={{ title: 'Download audio', description: 'Save this part of the recording to your computer. Audio is not kept on the server.' }}>
            <a href={part.url} download={downloadName} aria-label="Download audio" className="rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-ink">
              <Download className="size-3.5" />
            </a>
          </Tip>
        </span>
      </div>
      {part.status === 'error' && <p className="ml-7 mt-0.5 text-xs text-danger">{friendlyAiError(part.error ?? '')} The parts after it wait until you try again or skip it.</p>}
      {playing && <audio src={part.url} controls autoPlay className="ml-7 mt-1.5 h-9 w-[calc(100%-1.75rem)]" />}
    </li>
  )
}

// ---- saved transcripts -----------------------------------------------------------------------------------

function SavedList({ currentId, onOpen, onDelete, disabled }: { currentId: number | null; onOpen: (id: number) => void; onDelete: (id: number, title: string) => void; disabled: boolean }) {
  const list = useQuery({ queryKey: ['recordings'], queryFn: api.recordings })
  const [filter, setFilter] = useState('')
  const items = (list.data ?? []).filter((r) => !filter.trim() || `${r.title} ${r.preview}`.toLowerCase().includes(filter.trim().toLowerCase()))
  return (
    <Card className="p-4 sm:p-5">
      <h2 className="text-base font-semibold">
        Saved transcripts {list.data && <span className="text-xs font-normal text-faint">{list.data.length}</span>}
      </h2>
      {(list.data?.length ?? 0) > 6 && <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search saved transcripts" className="mt-3 h-8 text-xs" aria-label="Search saved transcripts" />}
      <div className="mt-3 max-h-[380px] space-y-1 overflow-y-auto">
        {list.isLoading ? (
          [0, 1, 2].map((i) => <Skeleton key={i} className="h-14" />)
        ) : list.isError ? (
          <p className="text-sm text-danger">Couldn't load saved transcripts: {(list.error as Error).message}</p>
        ) : !items.length ? (
          <p className="text-sm text-faint">{filter ? 'Nothing matches that search.' : 'Nothing saved yet. Press Save under the transcript to keep it here.'}</p>
        ) : (
          items.map((r) => (
            <div key={r.id} className={clsx('group flex items-start gap-1 rounded-lg border px-2.5 py-2', r.id === currentId ? 'border-accent/40 bg-accent/5' : 'border-transparent hover:bg-panel-2/60')}>
              <Tip disabled={disabled} block tip={{ title: 'Open', description: r.preview || 'Open this transcript in the editor.', disabledReason: 'Finish the recording or AI change first.' }}>
                <button onClick={() => onOpen(r.id)} disabled={disabled} className="min-w-0 flex-1 text-left disabled:cursor-not-allowed">
                  <div className="truncate text-sm font-medium">{r.title}</div>
                  <div className="mt-0.5 font-mono text-[0.6875rem] text-faint">
                    {ago(r.updated_at)} · {r.words.toLocaleString()} words{r.duration_seconds ? ` · ${longDuration(r.duration_seconds)}` : ''}
                  </div>
                </button>
              </Tip>
              <IconAction label="Delete" desc="Delete this saved transcript." onClick={() => onDelete(r.id, r.title)}>
                <Trash2 className="size-3.5" />
              </IconAction>
            </div>
          ))
        )}
      </div>
    </Card>
  )
}

// ---- master corrections ----------------------------------------------------------------------------------

function CorrectionsCard({
  wrong,
  setWrong,
  rightRef,
  text,
  onApplyToText,
  aiBusy,
}: {
  wrong: string
  setWrong: (v: string) => void
  rightRef: RefObject<HTMLInputElement | null>
  text: string
  onApplyToText: () => Promise<boolean>
  aiBusy: boolean
}) {
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['transcript-corrections'], queryFn: api.corrections })
  const [right, setRight] = useState('')
  const [filter, setFilter] = useState('')
  const items = list.data ?? []

  const saveList = useMutation({
    mutationFn: (next: Correction[]) => api.saveCorrections(next),
    onSuccess: (saved) => qc.setQueryData(['transcript-corrections'], saved),
    onError: (e: Error) => toast.error("The correction list wasn't saved", { description: e.message }),
  })

  const duplicate = items.find((c) => c.wrong.toLowerCase() === wrong.trim().toLowerCase())
  const addBlocker = !wrong.trim()
    ? 'Type the word as it was misheard.'
    : !right.trim()
      ? 'Type the correct spelling.'
      : wrong.trim() === right.trim()
        ? 'The two spellings are the same.'
        : null

  async function add() {
    if (addBlocker) return
    const entry = { wrong: wrong.trim(), right: right.trim() }
    const next = [entry, ...items.filter((c) => c.wrong.toLowerCase() !== entry.wrong.toLowerCase())]
    try {
      await saveList.mutateAsync(next)
    } catch {
      return
    }
    setWrong('')
    setRight('')
    const pattern = new RegExp(`(^|[^\\w])${entry.wrong.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}($|[^\\w])`, 'i')
    if (text && pattern.test(text) && !aiBusy) {
      await onApplyToText() // fix it in the open transcript too (undoable)
    } else {
      toast.success(duplicate ? 'Correction updated' : 'Added to master corrections', { description: `"${entry.wrong}" → "${entry.right}" from now on.` })
    }
  }

  const remove = (c: Correction) => saveList.mutate(items.filter((x) => x !== c))

  const shown = items.filter((c) => !filter.trim() || `${c.wrong} ${c.right}`.toLowerCase().includes(filter.trim().toLowerCase()))

  return (
    <Card className="p-4 sm:p-5">
      <div className="flex items-center gap-2">
        <SpellCheck className="size-4 text-accent" />
        <h2 className="text-base font-semibold">Master corrections</h2>
        <span className="text-xs text-faint">{items.length || ''}</span>
      </div>
      <p className="mt-1 text-sm text-muted">
        Names and terms speech recognition gets wrong. They're fixed in every new transcription, polish and AI change, and
        used as spelling hints while transcribing.
      </p>

      <form
        className="mt-3 space-y-2"
        onSubmit={(e) => {
          e.preventDefault()
          add()
        }}
      >
        <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-1.5">
          <Input value={wrong} onChange={(e) => setWrong(e.target.value)} placeholder="Heard as: Ted Co" maxLength={120} className="h-8 text-xs" aria-label="Misheard word" />
          <span className="text-faint">→</span>
          <Input ref={rightRef} value={right} onChange={(e) => setRight(e.target.value)} placeholder="Correct: TEDCO" maxLength={120} className="h-8 text-xs" aria-label="Correct spelling" />
        </div>
        {duplicate && <p className="text-xs text-faint">Already on the list as "{duplicate.right}". Adding will replace it.</p>}
        <Button
          type="submit"
          size="sm"
          className="w-full"
          loading={saveList.isPending}
          disabled={!!addBlocker}
          disabledReason={addBlocker ?? undefined}
          tip={{ title: 'Add correction', description: 'Save it to the master list. If the open transcript has the word, it is fixed there too (you can undo).' }}
        >
          {duplicate ? 'Update correction' : 'Add correction'}
        </Button>
      </form>

      {items.length > 8 && <Input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Search corrections" className="mt-3 h-8 text-xs" aria-label="Search corrections" />}

      <ul className="mt-3 max-h-[300px] space-y-0.5 overflow-y-auto">
        {list.isLoading ? (
          <Skeleton className="h-16" />
        ) : list.isError ? (
          <p className="text-sm text-danger">Couldn't load the list: {(list.error as Error).message}</p>
        ) : !items.length ? (
          <p className="text-xs text-faint">No corrections yet. Tip: select a misheard word in the transcript and press "Fix a word".</p>
        ) : (
          shown.map((c) => (
            <li key={c.wrong} className="flex items-center gap-2 rounded-md px-1.5 py-1 text-xs hover:bg-panel-2/60">
              <span className="min-w-0 truncate text-muted line-through decoration-faint">{c.wrong}</span>
              <span className="text-faint">→</span>
              <span className="min-w-0 flex-1 truncate font-medium">{c.right}</span>
              <button
                aria-label={`Remove correction for ${c.wrong}`}
                onClick={() => remove(c)}
                disabled={saveList.isPending}
                className="rounded p-1 text-faint hover:bg-panel-2 hover:text-danger disabled:opacity-40"
              >
                <X className="size-3.5" />
              </button>
            </li>
          ))
        )}
      </ul>
    </Card>
  )
}

// ---- small pieces ----------------------------------------------------------------------------------------

function SaveState({ dirty, saved, saving, empty }: { dirty: boolean; saved: boolean; saving: boolean; empty: boolean }) {
  if (empty) return null
  const label = saving ? 'Saving…' : dirty ? (saved ? 'Unsaved changes' : 'Not saved yet') : 'Saved'
  return (
    <span className={clsx('ml-auto rounded-md px-2 py-0.5 font-mono text-[0.6875rem]', dirty ? 'bg-accent/10 text-accent' : 'bg-success/10 text-success')}>
      {label}
    </span>
  )
}

function IconAction({
  label,
  desc,
  onClick,
  disabled,
  reason,
  children,
}: {
  label: string
  desc: string
  onClick: () => void
  disabled?: boolean
  reason?: string
  children: ReactNode
}) {
  return (
    <Tip disabled={disabled} tip={{ title: label, description: desc, disabledReason: reason }}>
      <button aria-label={label} onClick={onClick} disabled={disabled} className="rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40">
        {children}
      </button>
    </Tip>
  )
}
