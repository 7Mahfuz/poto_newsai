import { useMutation, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowUp,
  CircleAlert,
  CircleCheck,
  Copy,
  ExternalLink,
  FileSignature,
  Lightbulb,
  ListChecks,
  LoaderCircle,
  MessageSquareQuote,
  PenLine,
  RotateCcw,
  Sparkles,
  Trash2,
  Users,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../../components/Tooltip'
import { Button, Field, Select, Textarea } from '../../components/ui'
import { useConfirm } from '../../lib/confirm'
import { ago, plural } from '../../lib/format'
import type { Tone } from '../../lib/types'
import { ws as api } from '../../lib/workspace'
import type { Quote, Workspace, WorkspaceMessage } from '../../lib/workspace'
import { Modal } from './shared'

const STARTERS = [
  { label: 'Summarize', icon: ListChecks, text: 'Summarize the event: what happened, who spoke, and the main announcements, with times.' },
  { label: 'Key facts & numbers', icon: Lightbulb, text: 'List every concrete fact for a news story: names with titles, organizations, amounts, dates, deadlines and places. Cite where each comes from.' },
  { label: 'Story angles', icon: Sparkles, text: 'Suggest three angles for a Potomac24 story about this, each with a headline, why it matters to regional founders, and the quotes that support it.' },
]

const TONES: { value: Tone; label: string }[] = [
  { value: 'neutral', label: 'News story (standard)' },
  { value: 'brief', label: 'Brief (250–350 words)' },
  { value: 'detailed', label: 'Feature (600–800 words, subheads)' },
  { value: 'explanatory', label: 'Explainer (background, why it matters)' },
]

export function WorkspaceChat({ w, onFindSpeakers, onChanged }: { w: Workspace; onFindSpeakers: () => void; onChanged: () => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [text, setText] = useState('')
  const [pending, setPending] = useState<string | null>(null)
  const [quotesOpen, setQuotesOpen] = useState(false)
  const [articleOpen, setArticleOpen] = useState(false)
  const endRef = useRef<HTMLDivElement>(null)
  const boxRef = useRef<HTMLTextAreaElement>(null)
  const materials = w.item_list.filter((i) => i.enabled && i.status !== 'failed' && i.chars > 0).length
  const transcripts = w.item_list.filter((i) => i.enabled && i.kind === 'transcript' && i.chars > 0).length

  const refresh = () => qc.invalidateQueries({ queryKey: ['workspace', w.id] })

  const send = useMutation({
    mutationFn: (message: string) => api.chat(w.id, message),
    onMutate: (message) => {
      setPending(message)
      setText('')
    },
    onSuccess: () => refresh(),
    onError: (e: Error, message) => {
      setText(message) // nothing is lost: the question goes back into the box
      toast.error('No answer this time', { description: e.message })
    },
    onSettled: () => {
      setPending(null)
      onChanged()
    },
  })

  const clear = useMutation({
    mutationFn: () => api.clearChat(w.id),
    onSuccess: () => refresh(),
    onError: (e: Error) => toast.error("The conversation wasn't cleared", { description: e.message }),
  })

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [w.message_list.length, pending])

  const submit = (message = text) => {
    const m = message.trim()
    if (!m || send.isPending) return
    send.mutate(m)
  }
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  const busy = send.isPending
  const noMaterialReason = materials === 0 ? 'Attach material first (documents, pictures, recordings or transcripts on the right).' : undefined

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-1 pb-4 sm:px-2">
        {w.message_list.length === 0 && !pending ? (
          <EmptyChat materials={materials} onPick={(t) => submit(t)} disabled={busy} />
        ) : (
          w.message_list.map((m) => <Message key={m.id} m={m} w={w} onChanged={onChanged} />)
        )}
        {pending && (
          <>
            <Bubble role="user">{pending}</Bubble>
            <div className="flex items-center gap-2 pl-1 text-sm text-muted">
              <LoaderCircle className="size-4 animate-spin text-accent" />
              Reading {plural(materials, 'material')} and thinking… (free AI can take 15–40 seconds)
            </div>
          </>
        )}
        <div ref={endRef} />
      </div>

      <div className="border-t border-line-soft pt-3">
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          {STARTERS.map((s) => (
            <Chip key={s.label} icon={<s.icon className="size-3.5" />} onClick={() => submit(s.text)} disabled={busy} disabledReason={noMaterialReason ?? (busy ? 'Wait for the answer first.' : undefined)} tip={s.text}>
              {s.label}
            </Chip>
          ))}
          <Chip icon={<Users className="size-3.5" />} onClick={onFindSpeakers} tip="Let the AI match voices and labels to names from the agenda and introductions, then confirm them." disabled={materials === 0} disabledReason={noMaterialReason}>
            Find speakers
          </Chip>
          <Chip icon={<MessageSquareQuote className="size-3.5" />} onClick={() => setQuotesOpen(true)} tip="The strongest quotes, word for word, each checked against the transcript." disabled={busy || transcripts === 0} disabledReason={transcripts === 0 ? 'Add a recording or transcript first.' : 'Wait for the answer first.'}>
            Pull quotes
          </Chip>
          <Chip icon={<FileSignature className="size-3.5" />} onClick={() => setArticleOpen(true)} tip="Write a full draft in the Potomac24 house style from everything switched on. It also lands in the Potomac24 News Review." disabled={materials === 0} disabledReason={noMaterialReason} primary>
            Write article
          </Chip>
          {w.message_list.length > 0 && (
            <button
              type="button"
              onClick={async () => {
                if (await confirm({ title: 'Start the conversation over?', body: 'The messages go. Materials, speakers and drafts stay.', confirmLabel: 'Clear messages', tone: 'danger' }))
                  clear.mutate()
              }}
              className="ml-auto inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-faint hover:bg-panel-2 hover:text-ink"
            >
              <Trash2 className="size-3.5" /> Clear chat
            </button>
          )}
        </div>
        <div className="relative">
          <Textarea
            ref={boxRef}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
            rows={Math.min(8, Math.max(2, text.split('\n').length))}
            maxLength={8000}
            placeholder={materials ? 'Ask about the event, the speakers, the angle… (Enter to send, Shift+Enter for a new line)' : 'Attach material on the right, or ask a general question…'}
            aria-label="Message to the AI"
            className="resize-none pr-14"
            disabled={busy}
          />
          <Tip tip={{ title: 'Send', shortcut: 'Enter', disabledReason: busy ? 'Waiting for the answer.' : 'Type a message first.' }} disabled={busy || !text.trim()}>
            <button
              type="button"
              aria-label="Send"
              onClick={() => submit()}
              disabled={busy || !text.trim()}
              className="absolute right-2 bottom-2 grid size-9 place-items-center rounded-lg bg-accent text-on-accent transition-opacity hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-40"
            >
              {busy ? <LoaderCircle className="size-4 animate-spin" /> : <ArrowUp className="size-4" />}
            </button>
          </Tip>
        </div>
      </div>

      <QuotesDialog open={quotesOpen} wsId={w.id} onClose={() => setQuotesOpen(false)} onDone={() => { refresh(); onChanged() }} />
      <ArticleDialog open={articleOpen} w={w} materials={materials} onClose={() => setArticleOpen(false)} onStarted={() => { refresh(); onChanged() }} />
    </div>
  )
}

function Chip({ children, icon, onClick, disabled, disabledReason, tip, primary }: { children: ReactNode; icon: ReactNode; onClick: () => void; disabled?: boolean; disabledReason?: string; tip: string; primary?: boolean }) {
  return (
    <Tip tip={{ title: String(children), description: tip, disabledReason, effect: 'ai' }} disabled={disabled}>
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        className={clsx(
          'inline-flex h-7 items-center gap-1.5 rounded-pill border px-2.5 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45',
          primary ? 'border-accent/40 bg-accent/10 text-accent hover:bg-accent/20' : 'border-line bg-panel text-muted hover:border-faint hover:text-ink',
        )}
      >
        {icon}
        {children}
      </button>
    </Tip>
  )
}

function EmptyChat({ materials, onPick, disabled }: { materials: number; onPick: (t: string) => void; disabled: boolean }) {
  return (
    <div className="mx-auto max-w-lg py-10 text-center">
      <div className="mx-auto mb-4 grid size-12 place-items-center rounded-xl bg-panel-2 text-accent">
        <Sparkles className="size-5" />
      </div>
      <h3 className="display text-xl font-semibold">{materials ? 'Ask anything about this event' : 'Start by attaching the material'}</h3>
      <p className="mt-2 text-sm text-muted">
        {materials
          ? 'The AI reads everything switched on at the right and cites it as M1, M2… with transcript times, so every fact can be checked.'
          : 'Add the agenda, speaker bios, photos of slides, and the recordings (audio or video, hours long is fine) on the right. Then chat, find speakers, pull quotes and write the article here.'}
      </p>
      {materials > 0 && (
        <div className="mt-5 grid gap-2 text-left">
          {['What was announced, and by whom?', 'Which parts would make the best lead?', 'What is missing that I should ask the organizers?'].map((q) => (
            <button key={q} type="button" disabled={disabled} onClick={() => onPick(q)} className="rounded-lg border border-line-soft bg-panel px-3 py-2 text-sm text-muted hover:border-line hover:text-ink disabled:opacity-50">
              {q}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function Bubble({ role, children }: { role: 'user' | 'assistant'; children: ReactNode }) {
  return role === 'user' ? (
    <div className="flex justify-end">
      <div className="max-w-[85%] rounded-2xl rounded-br-md bg-accent/12 px-3.5 py-2 text-sm whitespace-pre-wrap text-ink">{children}</div>
    </div>
  ) : (
    <div className="max-w-full rounded-2xl rounded-bl-md border border-line-soft bg-panel px-4 py-3">{children}</div>
  )
}

const Markdown = ({ children }: { children: string }) => (
  <div className="prose prose-sm max-w-none text-ink dark:prose-invert prose-p:my-2 prose-li:my-0.5 prose-headings:mt-4 prose-headings:mb-2 prose-a:text-accent prose-strong:text-ink">
    <ReactMarkdown>{children}</ReactMarkdown>
  </div>
)

function Footer({ m }: { m: WorkspaceMessage }) {
  const trimmed = m.meta.trimmed ?? []
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-condensed text-xs text-faint">
      <span>{ago(m.created_at)}</span>
      {m.model && <span>{m.model.replace(/^gemini_web:/, 'gemini web: ')}</span>}
      {trimmed.length > 0 && (
        <Tip tip={{ title: 'Long material was shortened', description: `To fit one AI answer, only the passages most related to the question were read from: ${trimmed.map((t) => `${t.material} ${t.title} (${t.kept_percent}%)`).join(', ')}. Ask a narrower question if something seems missing.` }}>
          <span className="inline-flex items-center gap-1 text-accent">
            <CircleAlert className="size-3" /> read the most relevant parts of {trimmed.map((t) => t.material).join(', ')}
          </span>
        </Tip>
      )}
    </div>
  )
}

function Message({ m, w, onChanged }: { m: WorkspaceMessage; w: Workspace; onChanged: () => void }) {
  if (m.role === 'user') {
    if (m.kind === 'quotes') return <SystemLine icon={<MessageSquareQuote className="size-3.5" />}>{m.content}</SystemLine>
    if (m.kind === 'revision') return <Bubble role="user"><span className="text-faint">Change the draft: </span>{m.content}</Bubble>
    return <Bubble role="user">{m.content}</Bubble>
  }
  if (m.kind === 'note') return <SystemLine icon={<RotateCcw className="size-3.5" />}>{m.content}</SystemLine>
  if (m.kind === 'quotes') return <QuotesMessage m={m} />
  if (m.kind === 'article') return <ArticleMessage m={m} w={w} onChanged={onChanged} />
  if (m.kind === 'revision') return <RevisionMessage m={m} w={w} onChanged={onChanged} />
  return (
    <Bubble role="assistant">
      <Markdown>{m.content}</Markdown>
      <Footer m={m} />
    </Bubble>
  )
}

function SystemLine({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-center justify-center gap-1.5 text-xs text-faint">
      {icon}
      {children}
    </div>
  )
}

const CHECK = {
  exact: { label: 'Word for word', desc: 'Found word for word in the transcript (filler words aside).', cls: 'text-success bg-success/10 border-success/25', icon: CircleCheck },
  close: { label: 'Close', desc: 'Most of the words match the transcript, but not exactly. Compare with the recording before quoting.', cls: 'text-warning bg-warning/10 border-warning/25', icon: CircleAlert },
  not_found: { label: 'Not found', desc: "This wording isn't in the transcript. Don't use it as a quote unless you check the recording.", cls: 'text-danger bg-danger/10 border-danger/25', icon: CircleAlert },
} as const

function QuotesMessage({ m }: { m: WorkspaceMessage }) {
  const quotes = m.meta.quotes ?? []
  return (
    <Bubble role="assistant">
      <p className="text-sm font-medium">{m.content}</p>
      <ol className="mt-3 space-y-2.5">
        {quotes.map((q, i) => <QuoteCard key={i} q={q} />)}
      </ol>
      <Footer m={m} />
    </Bubble>
  )
}

function QuoteCard({ q }: { q: Quote }) {
  const c = CHECK[q.check]
  const copy = async () => {
    const line = `“${q.text}” said ${q.speaker}${q.role ? `, ${q.role}` : ''}.`
    try {
      await navigator.clipboard.writeText(line)
      toast.success('Quote copied', { description: line.slice(0, 120) })
    } catch {
      toast.error("Couldn't copy", { description: 'Select the text and copy it by hand.' })
    }
  }
  return (
    <li className="rounded-xl border border-line-soft bg-panel-2/40 p-3">
      <blockquote className="font-serif text-[0.9375rem] leading-relaxed text-ink">“{q.text}”</blockquote>
      <div className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
        <span className="font-medium text-ink">{q.speaker || 'Unknown speaker'}</span>
        {q.role && <span>{q.role}</span>}
        {(q.material || q.time) && <span className="font-condensed text-faint">{[q.material, q.time].filter(Boolean).join(' · ')}</span>}
        <Tip tip={{ title: c.label, description: c.desc }}>
          <span className={clsx('inline-flex items-center gap-1 rounded-pill border px-2 py-0.5 font-condensed text-[0.6875rem] uppercase tracking-wide', c.cls)}>
            <c.icon className="size-3" /> {c.label}
          </span>
        </Tip>
        <button type="button" onClick={copy} className="ml-auto inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-faint hover:bg-panel-2 hover:text-ink">
          <Copy className="size-3.5" /> Copy
        </button>
      </div>
      {q.why && <p className="mt-1 text-xs text-faint">{q.why}</p>}
    </li>
  )
}

function ReviseBox({ wsId, articleId, onDone }: { wsId: number; articleId: number; onDone: () => void }) {
  const qc = useQueryClient()
  const [instruction, setInstruction] = useState('')
  const revise = useMutation({
    mutationFn: () => api.revise(wsId, articleId, instruction.trim()),
    onSuccess: (msg) => {
      setInstruction('')
      toast.success('Draft changed', { description: msg.content })
      qc.invalidateQueries({ queryKey: ['workspace', wsId] })
      qc.invalidateQueries({ queryKey: ['article', articleId] })
      onDone()
    },
    onError: (e: Error) => toast.error("The draft wasn't changed", { description: e.message }),
  })
  return (
    <form
      className="mt-3 flex gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (instruction.trim()) revise.mutate()
      }}
    >
      <input
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        maxLength={2000}
        placeholder='Ask for a change, e.g. "shorter intro, lead with the winner"'
        aria-label="Change to the draft"
        className="h-9 min-w-0 flex-1 rounded-lg border border-line bg-panel px-3 text-sm placeholder:text-faint focus:border-accent/60 focus:outline-none"
        disabled={revise.isPending}
      />
      <Button size="sm" type="submit" variant="primary" icon={<PenLine className="size-3.5" />} loading={revise.isPending} disabled={!instruction.trim()} disabledReason="Type the change first." tip={{ title: 'Change the draft', description: 'The AI edits the draft as you ask, using only facts already in it or in the material. The earlier version is kept, so you can undo.', effect: 'ai' }}>
        Revise
      </Button>
    </form>
  )
}

function ArticleMessage({ m, w, onChanged }: { m: WorkspaceMessage; w: Workspace; onChanged: () => void }) {
  const draft = w.drafts.find((d) => d.article_id === m.article_id)
  const locked = draft?.article_status === 'approved' || draft?.article_status === 'published'
  return (
    <Bubble role="assistant">
      <div className="flex items-start gap-3">
        <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-success/10 text-success">
          <FileSignature className="size-4" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="text-xs text-muted">Draft written{draft?.article_status ? ` · ${draft.article_status === 'draft' ? 'in review' : draft.article_status}` : ''}</p>
          <p className="display mt-0.5 text-lg leading-snug font-semibold">{m.content}</p>
        </div>
        {m.article_id && (
          <Link to={`/review/${m.article_id}`} className="inline-flex h-8 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 font-condensed text-sm font-semibold hover:bg-panel-2">
            Open <ExternalLink className="size-3.5" />
          </Link>
        )}
      </div>
      {m.article_id && !locked && <ReviseBox wsId={w.id} articleId={m.article_id} onDone={onChanged} />}
      {locked && <p className="mt-2 text-xs text-faint">This story is {draft?.article_status}. To change it here, move it back to review on the Review page.</p>}
      <Footer m={m} />
    </Bubble>
  )
}

function RevisionMessage({ m, w, onChanged }: { m: WorkspaceMessage; w: Workspace; onChanged: () => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [show, setShow] = useState(false)
  const restore = useMutation({
    mutationFn: () => api.restore(w.id, m.id),
    onSuccess: () => {
      toast.success('Earlier version restored')
      qc.invalidateQueries({ queryKey: ['workspace', w.id] })
      if (m.article_id) qc.invalidateQueries({ queryKey: ['article', m.article_id] })
      onChanged()
    },
    onError: (e: Error) => toast.error("It wasn't restored", { description: e.message }),
  })
  return (
    <Bubble role="assistant">
      <p className="text-sm">
        <PenLine className="mr-1.5 inline size-3.5 text-accent" />
        {m.content}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" onClick={() => setShow((v) => !v)}>{show ? 'Hide' : 'Show'} before and after</Button>
        <Button
          size="sm"
          variant="ghost"
          icon={<RotateCcw className="size-3.5" />}
          loading={restore.isPending}
          tip={{ title: 'Undo this change', description: 'Put the draft back the way it was before this change.' }}
          onClick={async () => {
            if (await confirm({ title: 'Undo this change?', body: 'The draft goes back to the text it had before. Later changes are replaced too.', confirmLabel: 'Undo change' })) restore.mutate()
          }}
        >
          Undo
        </Button>
        {m.article_id && (
          <Link to={`/review/${m.article_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg px-3 font-condensed text-sm font-semibold text-muted hover:bg-panel-2 hover:text-ink">
            Open draft <ExternalLink className="size-3.5" />
          </Link>
        )}
      </div>
      {show && (
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          {(['before', 'after'] as const).map((k) => (
            <div key={k} className="rounded-lg border border-line-soft bg-panel-2/40 p-3">
              <div className="mb-1 font-condensed text-[0.6875rem] tracking-wide text-faint uppercase">{k}</div>
              <div className="max-h-72 overflow-y-auto text-sm"><Markdown>{m.meta[k] ?? ''}</Markdown></div>
            </div>
          ))}
        </div>
      )}
      <Footer m={m} />
    </Bubble>
  )
}

function QuotesDialog({ open, wsId, onClose, onDone }: { open: boolean; wsId: number; onClose: () => void; onDone: () => void }) {
  const [focus, setFocus] = useState('')
  const run = useMutation({
    mutationFn: () => api.quotes(wsId, focus.trim()),
    onSuccess: (m) => {
      toast.success('Quotes ready', { description: m.content })
      setFocus('')
      onDone()
      onClose()
    },
    onError: (e: Error) => toast.error('No quotes this time', { description: e.message }),
  })
  return (
    <Modal open={open} title="Pull quotes" onClose={onClose}>
      <form
        className="space-y-4 p-5"
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate()
        }}
      >
        <Field label="What should the quotes be about? (optional)" hint="Leave empty for the strongest quotes overall. Every quote is checked against the transcript word for word.">
          <input
            value={focus}
            onChange={(e) => setFocus(e.target.value)}
            maxLength={300}
            placeholder="e.g. funding for rural founders"
            className="h-10 w-full rounded-lg border border-line bg-panel px-3 text-sm placeholder:text-faint focus:border-accent/60 focus:outline-none"
          />
        </Field>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={run.isPending} icon={<MessageSquareQuote className="size-4" />}>Pull quotes</Button>
        </div>
      </form>
    </Modal>
  )
}

function ArticleDialog({ open, w, materials, onClose, onStarted }: { open: boolean; w: Workspace; materials: number; onClose: () => void; onStarted: () => void }) {
  const [tone, setTone] = useState<Tone>('neutral')
  const [note, setNote] = useState('')
  const off = w.item_list.filter((i) => !i.enabled).length
  const transcribing = w.item_list.filter((i) => i.status === 'transcribing').length
  const start = useMutation({
    mutationFn: () => api.writeArticle(w.id, { tone, note: note.trim() || null }),
    onSuccess: () => {
      toast.success('Writing the article', { description: 'It takes a minute or two. It appears in this chat and in the Potomac24 News Review when ready.' })
      setNote('')
      onStarted()
      onClose()
    },
    onError: (e: Error) => toast.error("The article wasn't started", { description: e.message }),
  })
  return (
    <Modal open={open} title="Write the article" onClose={onClose}>
      <form
        className="space-y-4 p-5"
        onSubmit={(e) => {
          e.preventDefault()
          start.mutate()
        }}
      >
        <p className="text-sm text-muted">
          The AI writes from the {plural(materials, 'material')} switched on{off ? ` (${off} switched off ${off === 1 ? 'is' : 'are'} left out)` : ''}, the event details, the confirmed speakers and the house style. Then it checks the wording is original and every fact is backed by the material.
        </p>
        {transcribing > 0 && (
          <p className="flex items-start gap-2 rounded-lg bg-warning/10 px-3 py-2 text-xs text-warning">
            <CircleAlert className="mt-px size-3.5 shrink-0" /> {plural(transcribing, 'recording is', 'recordings are')} still being transcribed. Only the parts done so far will be used.
          </p>
        )}
        {w.speakers.length === 0 && (
          <p className="flex items-start gap-2 rounded-lg bg-panel-2 px-3 py-2 text-xs text-muted">
            <Users className="mt-px size-3.5 shrink-0" /> Tip: confirm the speakers first (Find speakers), so the article names people correctly.
          </p>
        )}
        <Field label="Kind of story">
          <Select value={tone} onChange={(e) => setTone(e.target.value as Tone)}>
            {TONES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
        </Field>
        <Field label="Notes for the writer (optional)" hint="Angle, what to lead with, what to leave out. The house style is under Settings → Prompts → House style.">
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} placeholder="e.g. Lead with the $40M fund; mention the March deadline; skip the sponsor thank-yous." />
        </Field>
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" loading={start.isPending} icon={<FileSignature className="size-4" />} tip={{ title: 'Write article', description: 'Runs in the background (1–3 minutes); keep working meanwhile.', effect: 'ai' }}>
            Write article
          </Button>
        </div>
      </form>
    </Modal>
  )
}
