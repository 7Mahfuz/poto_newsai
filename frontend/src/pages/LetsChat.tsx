import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowUp, CircleAlert, Copy, Download, ImagePlus, LoaderCircle, MessageCircle, RefreshCw, RotateCcw, Settings2, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import { toast } from 'sonner'
import { Button, Field, ImageTextOption, Input, PageHeader, Select, Skeleton, Textarea, imageTextMissing, imageTextToSend } from '../components/ui'
import { ApiError, json, request } from '../lib/api'

type ProviderId = 'auto' | 'gemini_web' | 'gemini' | 'groq' | 'freemodel' | 'bynara' | 'tokenharbor' | 'openrouter'
type ProviderOption = {
  id: Exclude<ProviderId, 'auto'>
  label: string
  configured: boolean
  default_model: string
  models: string[]
  keys: { index: number; label: string; calls: number | null; resting_s: number }[]
}
type ModelGroup = 'chat' | 'unlisted' | 'paid' | 'special'
type ModelList = { models: { id: string; label: string; group: ModelGroup; keys: number[] }[]; error: string | null }
const GROUPS: { id: ModelGroup; label: string; note?: string }[] = [
  { id: 'chat', label: 'Chat models' },
  { id: 'unlisted', label: 'Not in the provider’s list, but still answer', note: 'The provider no longer lists this model, but it answered when tested. It may be retired soon.' },
  { id: 'paid', label: 'Paid plan only', note: 'This model needs credit (OpenRouter, NaraRouter or TokenHarbor): on an account without credit it answers with an error.' },
  { id: 'special', label: 'Special-purpose (speech, pictures, music, filters…)', note: 'This model is made for something other than text chat (speech, pictures, music, safety checks…). It may refuse or answer oddly here.' },
]
type Attempt = { provider: string; key: string | null; error: string }
type Reply = { reply: string; provider: string; provider_label: string; key: string; model: string; requested_model: string; ms: number; attempts: Attempt[] }
type Mode = 'chat' | 'picture'
type Shape = 'wide' | 'square' | 'portrait'
const SHAPES: { id: Shape; label: string }[] = [
  { id: 'wide', label: 'Wide 16:9 (story picture)' },
  { id: 'square', label: 'Square 1:1 (social post)' },
  { id: 'portrait', label: 'Tall 3:4 (cover)' },
]
type PictureAsk = { description: string; shape: Shape; text?: string }
type Picture = { image: string; content_type: string; bytes: number; model: string; shape: Shape; ms: number }
type PictureStatus = { available: boolean; accounts: number; resting: number; model: string }
type Msg =
  | { role: 'user'; content: string; picture?: PictureAsk }
  | { role: 'assistant'; content: string; meta: Reply }
  | { role: 'picture'; content: string; pic: Picture }
  | { role: 'error'; content: string; attempts: Attempt[] }

const chatApi = {
  options: () => request<ProviderOption[]>('/api/letschat/options'),
  models: (provider: string, refresh = false) => request<ModelList>(`/api/letschat/models?provider=${provider}${refresh ? '&refresh=true' : ''}`),
  send: (body: { messages: { role: 'user' | 'assistant'; content: string }[]; provider: ProviderId; key_index: number | null; model: string | null; system: string | null; temperature: number }) =>
    request<Reply>('/api/letschat', { method: 'POST', body: json(body) }),
  pictureStatus: () => request<PictureStatus>('/api/letschat/picture'),
  picture: (body: PictureAsk) => request<Picture>('/api/letschat/picture', { method: 'POST', body: json(body) }),
}

export function LetsChat() {
  const opts = useQuery({ queryKey: ['letschat-options'], queryFn: chatApi.options })
  const [provider, setProvider] = useState<ProviderId>('auto')
  const [keyIndex, setKeyIndex] = useState<string>('any')
  const [model, setModel] = useState('')
  const [customModel, setCustomModel] = useState(false)
  const [system, setSystem] = useState('')
  const [temperature, setTemperature] = useState(0.5)
  const [showSettings, setShowSettings] = useState(false)
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [text, setText] = useState('')
  // Picture mode: Cloudflare Workers AI makes a picture from the description (the only service used for pictures).
  const [mode, setMode] = useState<Mode>('chat')
  const [shape, setShape] = useState<Shape>('wide')
  const [picText, setPicText] = useState<string | null>(null)
  const picStatus = useQuery({ queryKey: ['letschat-picture'], queryFn: chatApi.pictureStatus, enabled: mode === 'picture' })
  const endRef = useRef<HTMLDivElement>(null)

  const current = useMemo(() => opts.data?.find((p) => p.id === provider), [opts.data, provider])
  const configuredCount = opts.data?.filter((p) => p.configured).length ?? 0
  // One model list per provider: switching provider loads (or reuses) that provider's own list.
  const qc = useQueryClient()
  const models = useQuery({
    queryKey: ['letschat-models', provider],
    queryFn: () => chatApi.models(provider),
    enabled: provider !== 'auto' && Boolean(current?.configured),
    staleTime: 10 * 60_000,
  })
  const reloadModels = useMutation({
    mutationFn: () => chatApi.models(provider, true),
    onSuccess: (data) => {
      qc.setQueryData(['letschat-models', provider], data)
      toast.success(`${current?.label ?? 'Provider'}: ${data.models.length} models`)
    },
    onError: (e: Error) => toast.error("Couldn't reload the models", { description: e.message }),
  })
  // With one key picked, only the models that key can use (accounts can differ).
  const modelList = useMemo(() => {
    const all = provider === 'auto' ? [] : (models.data?.models ?? [])
    if (keyIndex === 'any') return all
    return all.filter((m) => m.keys.length === 0 || m.keys.includes(Number(keyIndex)))
  }, [models.data, provider, keyIndex])
  const modelsLoading = models.isLoading || reloadModels.isPending

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: 'end' })
  }, [msgs.length])

  const send = useMutation({
    mutationFn: (history: Msg[]) =>
      chatApi.send({
        // Pictures and their descriptions are not part of the text conversation.
        messages: history
          .filter((m) => (m.role === 'user' && !m.picture) || m.role === 'assistant')
          .map((m) => ({ role: m.role as 'user' | 'assistant', content: m.content })),
        provider,
        key_index: provider !== 'auto' && keyIndex !== 'any' ? Number(keyIndex) : null,
        model: provider !== 'auto' && model.trim() ? model.trim() : null,
        system: system.trim() || null,
        temperature,
      }),
    onSuccess: (r) => setMsgs((m) => [...m, { role: 'assistant', content: r.reply, meta: r }]),
    onError: (e: Error) => {
      const attempts = e instanceof ApiError && Array.isArray(e.data?.attempts) ? (e.data.attempts as Attempt[]) : []
      setMsgs((m) => [...m, { role: 'error', content: e.message, attempts }])
    },
  })

  const makePicture = useMutation({
    mutationFn: (ask: PictureAsk) => chatApi.picture(ask),
    onSuccess: (pic, ask) => setMsgs((m) => [...m, { role: 'picture', content: ask.description, pic }]),
    onError: (e: Error) => setMsgs((m) => [...m, { role: 'error', content: e.message, attempts: [] }]),
    onSettled: () => qc.invalidateQueries({ queryKey: ['letschat-picture'] }),
  })
  const busy = send.isPending || makePicture.isPending

  const submit = (override?: Msg[]) => {
    if (busy) return
    let history = override
    if (!history) {
      const t = text.trim()
      if (!t) return
      if (mode === 'picture') {
        const ask: PictureAsk = { description: t, shape, text: imageTextToSend(picText) }
        setMsgs([...msgs, { role: 'user', content: t, picture: ask }])
        setText('')
        makePicture.mutate(ask)
        return
      }
      history = [...msgs, { role: 'user', content: t }]
      setText('')
    }
    setMsgs(history)
    send.mutate(history)
  }

  // Ask the last question again (e.g. after switching provider or key), or make the last picture again.
  const retry = () => {
    const lastUser = msgs.map((m) => m.role).lastIndexOf('user')
    if (lastUser < 0) return
    const last = msgs[lastUser]
    if (last.role === 'user' && last.picture) {
      if (busy) return
      setMsgs(msgs.slice(0, lastUser + 1))
      makePicture.mutate(last.picture)
    } else submit(msgs.slice(0, lastUser + 1))
  }

  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      submit()
    }
  }

  const picked = modelList.find((m) => m.id === model)

  const pickProvider = (id: ProviderId) => {
    setProvider(id)
    setKeyIndex('any')
    setModel('')
    setCustomModel(false)
  }

  const target = provider === 'auto' ? 'every provider in turn' : `${current?.label ?? provider}${keyIndex !== 'any' ? ` · key #${Number(keyIndex) + 1}` : ''}`
  const pic = picStatus.data
  const allResting = Boolean(pic && pic.accounts > 0 && pic.resting >= pic.accounts)
  const sendBlocked =
    mode === 'picture'
      ? busy
        ? 'Wait for the current answer first.'
        : pic && !pic.available
          ? 'Pictures need a Cloudflare account. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN (or CLOUDFLARE_ACCOUNTS) on the server.'
          : allResting
            ? 'Every Cloudflare account has used up today’s free picture limit. It resets at 00:00 UTC (7–8 pm Eastern).'
            : text.trim().length < 3
              ? 'Describe the picture first.'
              : imageTextMissing(picText)
      : !text.trim()
        ? 'Type a message first.'
        : busy
          ? 'Wait for the answer first.'
          : provider !== 'auto' && current && !current.configured
            ? `${current.label} has no key in .env.`
            : undefined

  return (
    <div className="mx-auto max-w-4xl">
      <PageHeader
        eyebrow="AI test"
        title="Let's chat"
        actions={
          msgs.length > 0 && (
            <Button size="sm" variant="ghost" icon={<Trash2 className="size-4" />} onClick={() => setMsgs([])} disabledReason={busy ? 'Wait for the answer first.' : undefined} disabled={busy}>
              New chat
            </Button>
          )
        }
      >
        Talk to any AI key the app has, to check it answers, or make a picture with Cloudflare. Nothing is saved: the chat and its pictures go when you leave or refresh the page (download a picture to keep it).
      </PageHeader>

      <div className="mb-4 rounded-2xl border border-line-soft bg-panel/40 p-3 sm:p-4">
        <div role="radiogroup" aria-label="What to do" className="mb-3 flex gap-1">
          {(
            [
              { id: 'chat', label: 'Chat', icon: <MessageCircle className="size-3.5" /> },
              { id: 'picture', label: 'Picture (Cloudflare)', icon: <ImagePlus className="size-3.5" /> },
            ] as const
          ).map((o) => (
            <button
              key={o.id}
              type="button"
              role="radio"
              aria-checked={mode === o.id}
              onClick={() => setMode(o.id)}
              className={
                'inline-flex h-8 items-center gap-1.5 rounded-md border px-3 font-condensed text-sm font-semibold transition-colors ' +
                (mode === o.id ? 'border-accent/50 bg-accent/10 font-medium text-accent' : 'border-line text-muted hover:border-faint hover:text-ink')
              }
            >
              {o.icon}
              {o.label}
            </button>
          ))}
        </div>
        {mode === 'picture' ? (
          <PictureSettings status={picStatus} shape={shape} setShape={setShape} picText={picText} setPicText={setPicText} disabled={busy} />
        ) : opts.isLoading ? (
          <Skeleton className="h-10" />
        ) : opts.isError ? (
          <p className="text-sm text-danger">Couldn't load the AI providers: {(opts.error as Error).message}</p>
        ) : (
          <>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[1fr_1fr_1.3fr_auto] lg:items-end">
              <Field label="Provider">
                <Select value={provider} onChange={(e) => pickProvider(e.target.value as ProviderId)}>
                  <option value="auto">Auto — first one that answers ({configuredCount} set up)</option>
                  {opts.data?.map((p) => (
                    <option key={p.id} value={p.id} disabled={!p.configured}>
                      {p.label} {p.configured ? `(${p.keys.length} key${p.keys.length === 1 ? '' : 's'})` : '— not set up'}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label="Key">
                <Select
                  value={keyIndex}
                  onChange={(e) => {
                    const k = e.target.value
                    setKeyIndex(k)
                    const m = models.data?.models.find((x) => x.id === model)
                    if (k !== 'any' && m && m.keys.length > 0 && !m.keys.includes(Number(k))) setModel('')
                  }}
                  disabled={provider === 'auto'}
                  tip={provider === 'auto' ? { title: 'Pick a provider first', description: 'Auto tries every key of every provider until one answers.' } : undefined}
                >
                  <option value="any">Any key — first that answers</option>
                  {current?.keys.map((k) => (
                    <option key={k.index} value={k.index}>
                      {k.label}
                      {k.resting_s > 0 ? ` (rate-limited, ${Math.ceil(k.resting_s / 60)} min left)` : ''}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field label={provider === 'auto' ? 'Model' : modelsLoading ? `Model · loading ${current?.label ?? ''}…` : `Model · ${modelList.length} for ${current?.label ?? provider}${keyIndex !== 'any' ? ` key #${Number(keyIndex) + 1}` : ''}`}>
                <div className="flex gap-1.5">
                  <Select
                    value={customModel ? '__custom' : model}
                    onChange={(e) => {
                      if (e.target.value === '__custom') {
                        setCustomModel(true)
                        setModel('')
                      } else {
                        setCustomModel(false)
                        setModel(e.target.value)
                      }
                    }}
                    disabled={provider === 'auto' || modelsLoading}
                    tip={provider === 'auto' ? { title: 'Pick a provider first', description: 'Auto uses each provider’s default model.' } : undefined}
                  >
                    <option value="">{provider === 'auto' ? 'Each provider’s default' : modelsLoading ? 'Loading models…' : `Default (${current?.default_model})`}</option>
                    {provider !== 'auto' &&
                      GROUPS.map((g) => {
                        const list = modelList.filter((m) => m.group === g.id)
                        return list.length === 0 ? null : (
                          <optgroup key={g.id} label={`${g.label} (${list.length})`}>
                            {list.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.label}
                              </option>
                            ))}
                          </optgroup>
                        )
                      })}
                    {provider !== 'auto' && <option value="__custom">Other — type a model name…</option>}
                  </Select>
                  <Button
                    variant="ghost"
                    className="shrink-0 px-2.5"
                    icon={<RefreshCw className={modelsLoading ? 'size-4 animate-spin' : 'size-4'} />}
                    onClick={() => reloadModels.mutate()}
                    disabled={provider === 'auto' || modelsLoading}
                    disabledReason={provider === 'auto' ? 'Pick a provider first.' : undefined}
                    tip={`Ask ${current?.label ?? 'the provider'} for its model list again.`}
                    aria-label="Reload models"
                  />
                </div>
              </Field>
              <Button variant={showSettings ? 'primary' : 'outline'} icon={<Settings2 className="size-4" />} onClick={() => setShowSettings((v) => !v)}>
                More
              </Button>
            </div>
            {provider !== 'auto' && models.data?.error && (
              <p className="mt-2 text-xs text-danger">Couldn't get the live model list, showing the usual ones instead: {models.data.error}</p>
            )}
            {customModel && (
              <div className="mt-3">
                <Field label="Model name" hint="Exactly as the provider spells it.">
                  <Input value={model} onChange={(e) => setModel(e.target.value)} placeholder={current?.default_model} autoFocus />
                </Field>
              </div>
            )}
            {picked && GROUPS.find((g) => g.id === picked.group)?.note && <p className="mt-2 text-xs text-muted">{GROUPS.find((g) => g.id === picked.group)?.note}</p>}
            {showSettings && (
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <Field label={`Temperature: ${temperature.toFixed(1)}`} hint="Low = focused and repeatable, high = more varied. The Gemini web API ignores it.">
                  <input type="range" min={0} max={1.5} step={0.1} value={temperature} onChange={(e) => setTemperature(Number(e.target.value))} className="h-10 w-full accent-[var(--c-accent)]" />
                </Field>
                <div className="sm:col-span-2">
                  <Field label="System prompt (optional)" hint="How the AI should behave. Empty = a plain helpful assistant.">
                    <Textarea rows={2} value={system} onChange={(e) => setSystem(e.target.value)} placeholder="e.g. You are a Potomac24 news editor. Answer in short bullet points." />
                  </Field>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      <div className="flex h-[calc(100dvh-24rem)] min-h-[420px] flex-col rounded-2xl border border-line-soft bg-panel/40 p-3 sm:p-4">
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-1 pb-4">
          {msgs.length === 0 && !busy && (
            <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-muted">
              {mode === 'picture' ? <ImagePlus className="size-8 text-faint" /> : <MessageCircle className="size-8 text-faint" />}
              <p className="text-sm">
                {mode === 'picture'
                  ? 'Describe the picture you want, e.g. “a yellow school bus on a quiet Silver Spring street in the morning”. No real people’s faces or logos.'
                  : 'Ask anything. Replies show which provider, key and model answered, and how long it took.'}
              </p>
            </div>
          )}
          {msgs.map((m, i) => (
            <MessageView key={i} m={m} onRetry={i === msgs.length - 1 && m.role === 'error' ? retry : undefined} />
          ))}
          {busy && (
            <div className="flex items-center gap-2 pl-1 text-sm text-muted">
              <LoaderCircle className="size-4 animate-spin text-accent" />
              {makePicture.isPending ? 'Making the picture with Cloudflare… (usually 5–60 seconds)' : `Asking ${target}… (the Gemini web API can take 15–40 seconds)`}
            </div>
          )}
          <div ref={endRef} />
        </div>

        <div className="flex items-end gap-2 border-t border-line-soft pt-3">
          <Textarea
            rows={2}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={onKey}
            maxLength={mode === 'picture' ? 1500 : undefined}
            placeholder={mode === 'picture' ? 'Describe the picture… (Enter to make it)' : 'Message… (Enter to send, Shift+Enter for a new line)'}
            className="min-h-[3rem] flex-1 resize-none"
          />
          <Button
            variant="primary"
            icon={mode === 'picture' ? <ImagePlus className="size-4" /> : <ArrowUp className="size-4" />}
            onClick={() => submit()}
            disabled={Boolean(sendBlocked)}
            disabledReason={sendBlocked}
            loading={busy}
          >
            {mode === 'picture' ? 'Make picture' : 'Send'}
          </Button>
        </div>
      </div>
    </div>
  )
}

function PictureSettings({ status, shape, setShape, picText, setPicText, disabled }: {
  status: { data?: PictureStatus; isLoading: boolean; isError: boolean; error: unknown }
  shape: Shape
  setShape: (s: Shape) => void
  picText: string | null
  setPicText: (v: string | null) => void
  disabled: boolean
}) {
  const s = status.data
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-[minmax(0,16rem)_1fr] sm:items-start">
        <Field label="Shape">
          <Select value={shape} onChange={(e) => setShape(e.target.value as Shape)} disabled={disabled}>
            {SHAPES.map((o) => (
              <option key={o.id} value={o.id}>
                {o.label}
              </option>
            ))}
          </Select>
        </Field>
        <div className="sm:pt-6">
          <ImageTextOption value={picText} onChange={setPicText} disabled={disabled} />
        </div>
      </div>
      <p className="text-xs text-muted">
        {status.isLoading ? (
          'Checking the Cloudflare accounts…'
        ) : status.isError ? (
          <span className="text-danger">Couldn't check the Cloudflare accounts: {(status.error as Error).message}</span>
        ) : !s?.available ? (
          <span className="text-danger">Pictures aren't set up: add a Cloudflare account (CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN, or CLOUDFLARE_ACCOUNTS) on the server.</span>
        ) : (
          <>
            Cloudflare Workers AI · {s.accounts} account{s.accounts === 1 ? '' : 's'}
            {s.resting > 0 ? ` (${s.resting} resting after today’s limit)` : ''} · model <span className="font-mono">{s.model}</span> · about 80 free
            pictures a day per account, shared with the rest of the app.
          </>
        )}
      </p>
    </div>
  )
}

function MessageView({ m, onRetry }: { m: Msg; onRetry?: () => void }) {
  if (m.role === 'user')
    return (
      <div className="flex flex-col items-end gap-1">
        {m.picture && (
          <span className="inline-flex items-center gap-1 text-[0.6875rem] text-faint">
            <ImagePlus className="size-3" /> Picture · {SHAPES.find((o) => o.id === m.picture?.shape)?.label}
            {m.picture.text ? ` · text “${m.picture.text}”` : ''}
          </span>
        )}
        <div className="max-w-[85%] rounded-2xl rounded-br-md bg-accent/12 px-3.5 py-2 text-sm whitespace-pre-wrap text-ink">{m.content}</div>
      </div>
    )
  if (m.role === 'picture') {
    const ext = m.pic.content_type.split('/')[1]?.replace('jpeg', 'jpg') || 'png'
    return (
      <div className="max-w-full rounded-2xl rounded-bl-md border border-line-soft bg-panel px-4 py-3">
        <img src={m.pic.image} alt={m.content} className="max-h-[28rem] w-auto max-w-full rounded-lg border border-line-soft" />
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-condensed text-xs text-faint">
          <span>Cloudflare Workers AI</span>
          <span>{m.pic.model}</span>
          <span>{Math.round(m.pic.bytes / 1024)} KB</span>
          <span>{(m.pic.ms / 1000).toFixed(1)} s</span>
          <a href={m.pic.image} download={`ai-picture-${m.pic.shape}.${ext}`} className="inline-flex items-center gap-1 hover:text-ink">
            <Download className="size-3" /> Download
          </a>
        </div>
        <p className="mt-1.5 text-[0.6875rem] text-faint">AI-generated illustration: label it as such if you publish it, and check any lettering for misspellings.</p>
      </div>
    )
  }
  if (m.role === 'error')
    return (
      <div className="rounded-2xl rounded-bl-md border border-danger/30 bg-danger/5 px-4 py-3 text-sm">
        <p className="flex items-start gap-2 font-medium text-danger">
          <CircleAlert className="mt-0.5 size-4 shrink-0" /> {m.content}
        </p>
        <Attempts attempts={m.attempts} />
        {onRetry && (
          <Button size="sm" className="mt-3" icon={<RotateCcw className="size-3.5" />} onClick={onRetry} tip="Try the same request again — for a chat, switch provider or key above first if you like.">
            Try again
          </Button>
        )}
      </div>
    )
  return (
    <div className="max-w-full rounded-2xl rounded-bl-md border border-line-soft bg-panel px-4 py-3">
      <div className="prose prose-sm max-w-none text-ink dark:prose-invert prose-p:my-2 prose-li:my-0.5 prose-headings:mt-4 prose-headings:mb-2 prose-a:text-accent prose-strong:text-ink">
        <ReactMarkdown>{m.content}</ReactMarkdown>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-condensed text-xs text-faint">
        <span>{m.meta.provider_label}</span>
        <span>{m.meta.key}</span>
        <span>{m.meta.model}</span>
        {m.meta.requested_model && m.meta.requested_model !== 'gemini' && m.meta.model !== m.meta.requested_model && (
          <span className="text-danger" title="The provider answered with a different model than the one picked.">
            (asked for {m.meta.requested_model})
          </span>
        )}
        <span>{(m.meta.ms / 1000).toFixed(1)} s</span>
        <button
          type="button"
          className="inline-flex items-center gap-1 hover:text-ink"
          onClick={() => navigator.clipboard.writeText(m.content).then(() => toast.success('Copied'), () => toast.error("Couldn't copy"))}
        >
          <Copy className="size-3" /> Copy
        </button>
      </div>
      {m.meta.attempts.length > 0 && <Attempts attempts={m.meta.attempts} title="Failed before this answer" />}
    </div>
  )
}

function Attempts({ attempts, title = 'What was tried' }: { attempts: Attempt[]; title?: string }) {
  if (attempts.length === 0) return null
  return (
    <details className="mt-2 text-xs text-muted">
      <summary className="cursor-pointer select-none">
        {title} ({attempts.length})
      </summary>
      <ul className="mt-1.5 space-y-1 font-condensed text-xs">
        {attempts.map((a, i) => (
          <li key={i} className="break-words">
            <span className="text-ink">{a.provider}</span>
            {a.key && <span> · {a.key}</span>} — {a.error}
          </li>
        ))}
      </ul>
    </details>
  )
}
