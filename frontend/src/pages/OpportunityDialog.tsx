import { useMutation } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, ExternalLink, ImagePlus, Link2, LoaderCircle, PencilLine, Sparkles, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Field, Input, SafeImg, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { prepareImage, toBase64 } from '../lib/files'
import { host } from '../lib/format'
import { KIND_COPY, REGIONS, STATUS_COPY, STATUS_ORDER, isWebLink, regionSet, regionString } from '../lib/opportunities'
import type { Opportunity, OpportunityInput, OpportunityKind, OpportunityPreview } from '../lib/types'

export type DialogState =
  | { mode: 'link' }
  | { mode: 'new'; initial?: Partial<OpportunityInput> }
  | { mode: 'edit'; item: Opportunity }

type Notice = { tone: 'ok' | 'warn'; text: ReactNode }

const EMPTY: Omit<OpportunityInput, 'kind'> = {
  status: 'approved',
  found_via: 'manual',
  title: '',
  organizer: null,
  summary: null,
  details: null,
  eligibility: null,
  amount: null,
  deadline: null,
  event_date: null,
  event_time: null,
  location: null,
  region: null,
  apply_url: null,
  source_url: null,
  image_url: null,
  image_credit: null,
}

/** One dialog for the three ways in: read a link, type by hand, or edit a saved card. */
export function OpportunityDialog({
  kind,
  state,
  onClose,
  onSaved,
}: {
  kind: OpportunityKind
  state: DialogState | null
  onClose: () => void
  onSaved: (o: Opportunity) => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  // After a link is read, the dialog switches to the form, prefilled.
  const [filled, setFilled] = useState<{ initial: Partial<OpportunityInput>; notice?: Notice; links?: OpportunityPreview['apply_links'] } | null>(null)

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (state && !d.open) d.showModal()
    if (!state && d.open) d.close()
  }, [state])

  const close = () => {
    setFilled(null)
    onClose()
  }

  const copy = KIND_COPY[kind]
  let title = `Add a ${copy.one}`
  let body: ReactNode = null
  if (state?.mode === 'link' && !filled) {
    title = `Add a ${copy.one} from a link`
    body = <LinkStep kind={kind} onFilled={setFilled} onByHand={(url) => setFilled({ initial: { source_url: url, found_via: 'manual' } })} />
  } else if (state) {
    const editing = state.mode === 'edit' ? state.item : null
    if (editing) title = `Edit: ${editing.title}`
    // A saved card keeps how it was found; the form only edits its details and status.
    const savedFields: Partial<OpportunityInput> | null = editing ? (({ found_via: _f, ...rest }) => rest)(editing) : null
    const initial = savedFields ?? filled?.initial ?? (state.mode === 'new' ? state.initial : undefined) ?? {}
    body = (
      <OpportunityForm
        key={editing?.id ?? (filled ? 'filled' : 'new')}
        kind={kind}
        editing={editing}
        initial={initial}
        notice={filled?.notice}
        applyLinks={filled?.links}
        onCancel={close}
        onSaved={(o) => {
          onSaved(o)
          close()
        }}
      />
    )
  }

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      aria-labelledby="opp-dialog-title"
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(46rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      {state && (
        <div className="flex max-h-[calc(100dvh-2rem)] flex-col">
          <div className="flex items-start justify-between gap-4 border-b border-line-soft px-6 py-4">
            <h2 id="opp-dialog-title" className="display min-w-0 truncate text-xl font-semibold">{title}</h2>
            <Tip tip={{ title: 'Close', description: 'Close without saving.', shortcut: 'Esc' }}>
              <button type="button" aria-label="Close" onClick={close} className="-mr-2 rounded-lg p-2 text-muted hover:bg-panel-2 hover:text-ink">
                <X className="size-5" />
              </button>
            </Tip>
          </div>
          {body}
        </div>
      )}
    </dialog>
  )
}

// ---- Step 1 of "from a link" ---------------------------------------------------------------------------------

function LinkStep({
  kind,
  onFilled,
  onByHand,
}: {
  kind: OpportunityKind
  onFilled: (v: { initial: Partial<OpportunityInput>; notice?: Notice; links?: OpportunityPreview['apply_links'] }) => void
  onByHand: (url: string) => void
}) {
  const [url, setUrl] = useState('')
  const copy = KIND_COPY[kind]
  const read = useMutation({
    mutationFn: () => api.previewOpportunity(url.trim(), kind),
    onSuccess: (p) => {
      const { is_opportunity, reason, ai_model, apply_links, already_saved_id, ...fields } = p
      let notice: Notice = {
        tone: 'ok',
        text: 'The AI filled this in from the page. Check each field before saving. Empty fields were not on the page.',
      }
      if (already_saved_id) notice = { tone: 'warn', text: 'This link is already saved. Close this and edit the saved card instead.' }
      else if (!is_opportunity)
        notice = {
          tone: 'warn',
          text: (
            <>
              The AI doesn't think this is {kind === 'event' ? 'an upcoming event for Potomac24 readers' : `an open ${copy.one}`}
              {reason ? `: ${reason.charAt(0).toLowerCase()}${reason.slice(1).replace(/\.$/, '')}` : ''}. Check the page. You can
              still save it.
            </>
          ),
        }
      else if (p.kind !== kind)
        notice = {
          tone: 'warn',
          text: `The AI thinks this is ${KIND_COPY[p.kind].a}, so it will be saved under ${KIND_COPY[p.kind].title}. Change "Type" if that's wrong.`,
        }
      onFilled({ initial: { ...fields, found_via: 'link', ai_model, status: 'approved' }, notice, links: apply_links })
    },
  })

  const valid = isWebLink(url)
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (valid) read.mutate()
  }

  return (
    <form onSubmit={submit} className="space-y-4 overflow-y-auto px-6 py-5">
      <p className="text-sm text-muted">
        Paste the web address of {copy.examples}. NewsAI reads the page and fills in {copy.reads}. You check everything
        before it's saved.
      </p>
      <Field label="Web address" hint="Starts with https://">
        <Input
          type="url"
          autoFocus
          placeholder="https://"
          value={url}
          onChange={(e) => {
            setUrl(e.target.value)
            read.reset()
          }}
        />
      </Field>

      {read.isPending && (
        <div className="flex items-center gap-3 rounded-xl border border-line-soft bg-panel-2/60 px-4 py-3 text-sm text-muted" role="status">
          <LoaderCircle className="size-4 shrink-0 animate-spin text-accent" />
          Reading the page and filling in the details. This takes 10 to 30 seconds.
        </div>
      )}
      {read.isError && (
        <div className="rounded-xl border border-danger/30 bg-danger/8 px-4 py-3 text-sm" role="alert">
          <p className="flex gap-2 text-ink">
            <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
            {read.error.message}
          </p>
          <Button type="button" size="sm" variant="outline" className="mt-3" icon={<PencilLine className="size-4" />} onClick={() => onByHand(url.trim())}>
            Fill in by hand instead
          </Button>
        </div>
      )}

      <div className="flex flex-col-reverse gap-2 border-t border-line-soft pt-4 sm:flex-row sm:items-center sm:justify-between">
        <Button type="button" variant="ghost" icon={<PencilLine className="size-4" />} onClick={() => onByHand(valid ? url.trim() : '')}>
          No link? Fill in by hand
        </Button>
        <Button
          type="submit"
          variant="primary"
          loading={read.isPending}
          disabled={!valid}
          disabledReason={read.isPending ? 'Reading the page…' : 'Paste a full web address first (starting with https://).'}
          icon={<Sparkles className="size-4" />}
          tip={{ title: 'Read the page', description: 'NewsAI reads the page and the AI fills in the form. Nothing is saved yet.' }}
        >
          Read the page
        </Button>
      </div>
    </form>
  )
}

// ---- The form ----------------------------------------------------------------------------------------------------

function OpportunityForm({
  kind: pageKind,
  editing,
  initial,
  notice,
  applyLinks,
  onCancel,
  onSaved,
}: {
  kind: OpportunityKind
  editing: Opportunity | null
  initial: Partial<OpportunityInput>
  notice?: Notice
  applyLinks?: OpportunityPreview['apply_links']
  onCancel: () => void
  onSaved: (o: Opportunity) => void
}) {
  const confirm = useConfirm()
  const fileRef = useRef<HTMLInputElement>(null)
  const [f, setF] = useState<OpportunityInput>(() => ({ ...EMPTY, kind: pageKind, ...initial }) as OpportunityInput)
  const [error, setError] = useState<string | null>(null)
  const copy = KIND_COPY[f.kind]
  const set = <K extends keyof OpportunityInput>(k: K, v: OpportunityInput[K]) => setF((prev) => ({ ...prev, [k]: v }))
  const text = (k: keyof OpportunityInput) => ((f[k] as string | null) ?? '')
  const regions = regionSet(f.region)

  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, title: f.title.trim() }
      return editing ? api.updateOpportunity(editing.id, body) : api.createOpportunity(body)
    },
    onSuccess: (o) => {
      const where = o.kind !== pageKind ? ` It's on the ${KIND_COPY[o.kind].title} page.` : ''
      toast.success(editing ? 'Changes saved' : `Saved “${o.title}”`, {
        description: (o.status === 'approved' ? 'It is live.' : o.status === 'review' ? 'It is waiting in To review.' : 'It is hidden.') + where,
      })
      onSaved(o)
    },
    onError: (e: Error) => setError(e.message.replace(/^Value error, /, '')),
  })

  const remove = useMutation({
    mutationFn: () => api.deleteOpportunity(editing!.id),
    onSuccess: () => {
      toast.success(`Deleted “${editing!.title}”`)
      onSaved(editing!)
    },
    onError: (e: Error) => setError(e.message),
  })

  const upload = useMutation({
    mutationFn: async (file: File) => {
      const blob = await prepareImage(file)
      if (blob.size > 6 * 1024 * 1024) throw new Error('That picture is over 6 MB even after shrinking. Choose a smaller one.')
      return api.uploadImage(file.name, await toBase64(blob))
    },
    onSuccess: (up) => {
      setF((prev) => ({ ...prev, image_url: up.url, image_credit: prev.image_credit?.startsWith('From ') ? null : prev.image_credit }))
      toast.success('Picture uploaded')
    },
    onError: (e: Error) => toast.error("The picture wasn't uploaded", { description: e.message }),
  })

  function problem(): string | null {
    if (!f.title.trim()) return 'Give it a name.'
    if (f.kind === 'event' && !f.event_date) return 'Add the event day, so it can be listed in date order.'
    for (const [k, label] of [['apply_url', copy.applyLabel], ['source_url', 'Found on'], ['image_url', 'Picture']] as const) {
      const v = (f[k] ?? '').trim()
      if (v && !isWebLink(v)) return `${label}: use a full web address starting with https://`
    }
    return null
  }

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const p = problem()
    setError(p)
    if (!p) save.mutate()
  }

  async function askDelete() {
    const ok = await confirm({
      title: `Delete “${editing!.title}”?`,
      body: <p>It's removed for good. If it came from a search, the same link won't be suggested again.</p>,
      confirmLabel: 'Delete',
      tone: 'danger',
    })
    if (ok) remove.mutate()
  }

  const toggleRegion = (r: string) => {
    const next = new Set(regions)
    if (r === 'National') {
      if (next.has('National')) next.clear()
      else {
        next.clear()
        next.add('National')
      }
    } else {
      next.delete('National')
      if (next.has(r)) next.delete(r)
      else next.add(r)
    }
    set('region', regionString(next))
  }

  return (
    <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col" noValidate>
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-6 py-5">
        {notice && (
          <p
            className={clsx(
              'flex gap-2 rounded-xl border px-4 py-3 text-sm',
              notice.tone === 'ok' ? 'border-success/25 bg-success/8 text-ink' : 'border-accent/30 bg-accent/8 text-ink',
            )}
          >
            {notice.tone === 'ok' ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" /> : <CircleAlert className="mt-0.5 size-4 shrink-0 text-warning" />}
            <span>{notice.text}</span>
          </p>
        )}

        <div className="grid gap-4 sm:grid-cols-2">
          <Segmented
            label="Type"
            value={f.kind}
            options={[
              { value: 'funding', label: 'Funding' },
              { value: 'pitch', label: 'Pitch competition' },
              { value: 'event', label: 'Event' },
            ]}
            onChange={(v) => set('kind', v)}
          />
          <Segmented
            label="Show it as"
            value={f.status}
            options={STATUS_ORDER.map((s) => ({ value: s, label: STATUS_COPY[s].tab, title: STATUS_COPY[s].help }))}
            onChange={(v) => set('status', v)}
          />
        </div>

        <Field label="Name *">
          <Input value={f.title} onChange={(e) => set('title', e.target.value)} placeholder={copy.titlePlaceholder} maxLength={300} />
        </Field>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Run by">
            <Input value={text('organizer')} onChange={(e) => set('organizer', e.target.value || null)} placeholder="Organization" maxLength={200} />
          </Field>
          <Field label={copy.amountLabel} hint={copy.amountHint}>
            <Input value={text('amount')} onChange={(e) => set('amount', e.target.value || null)} maxLength={120} />
          </Field>
          {f.kind === 'event' ? (
            <>
              <Field label={`${copy.eventLabel} *`} hint="The first day, if it runs several days.">
                <Input type="date" value={text('event_date')} onChange={(e) => set('event_date', e.target.value || null)} />
              </Field>
              <Field label="Time" hint="As written, e.g. “6:00 PM - 8:00 PM”.">
                <Input value={text('event_time')} onChange={(e) => set('event_time', e.target.value || null)} maxLength={60} />
              </Field>
              <Field label={copy.deadlineLabel} hint="Only if registration closes early.">
                <Input type="date" value={text('deadline')} onChange={(e) => set('deadline', e.target.value || null)} />
              </Field>
            </>
          ) : (
            <>
              <Field label={copy.deadlineLabel} hint="Leave empty if the page doesn't say.">
                <Input type="date" value={text('deadline')} onChange={(e) => set('deadline', e.target.value || null)} />
              </Field>
              <Field label={copy.eventLabel}>
                <Input type="date" value={text('event_date')} onChange={(e) => set('event_date', e.target.value || null)} />
              </Field>
            </>
          )}
        </div>

        <div className="space-y-1.5">
          <span className="text-[0.8125rem] font-medium text-muted">Region</span>
          <div className="flex flex-wrap gap-2">
            {[...REGIONS, 'National'].map((r) => (
              <button
                key={r}
                type="button"
                aria-pressed={regions.has(r)}
                onClick={() => toggleRegion(r)}
                className={clsx(
                  'h-8 rounded-lg border px-3 font-condensed text-xs transition-colors',
                  regions.has(r) ? 'border-accent bg-accent/12 text-ink' : 'border-line bg-panel text-muted hover:border-faint',
                )}
              >
                {r}
              </button>
            ))}
          </div>
        </div>

        <Field label="Location" hint="City or venue, or “Online”.">
          <Input value={text('location')} onChange={(e) => set('location', e.target.value || null)} maxLength={200} />
        </Field>

        <div className="space-y-1.5">
          <Field label={copy.applyLabel} hint={copy.applyHint}>
            <div className="flex gap-2">
              <Input type="url" value={text('apply_url')} onChange={(e) => set('apply_url', e.target.value || null)} placeholder="https://" />
              {f.apply_url && isWebLink(f.apply_url) && (
                <Tip tip={{ title: `Open the ${copy.applyLabel.toLowerCase()}`, description: 'Check it opens the right page (new tab).' }}>
                  <a href={f.apply_url} target="_blank" rel="noreferrer" className="grid size-10 shrink-0 place-items-center rounded-lg border border-line text-muted hover:text-ink">
                    <ExternalLink className="size-4" />
                  </a>
                </Tip>
              )}
            </div>
          </Field>
          {applyLinks && applyLinks.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs text-faint">
              <span>Links found on the page:</span>
              {applyLinks.map((l) => (
                <Tip key={l.url} tip={{ title: `Use as ${copy.applyLabel.toLowerCase()}`, description: l.url }}>
                  <button
                    type="button"
                    onClick={() => set('apply_url', l.url)}
                    className={clsx(
                      'max-w-[16rem] truncate rounded-md border px-2 py-0.5 transition-colors',
                      f.apply_url === l.url ? 'border-accent text-ink' : 'border-line text-muted hover:border-faint hover:text-ink',
                    )}
                  >
                    {l.text || host(l.url)}
                  </button>
                </Tip>
              ))}
            </div>
          )}
        </div>

        <Field label="Summary" hint="One or two sentences: what it is and who it's for.">
          <Textarea rows={2} value={text('summary')} onChange={(e) => set('summary', e.target.value || null)} maxLength={1200} />
        </Field>
        <Field label={copy.eligibilityLabel}>
          <Textarea rows={2} value={text('eligibility')} onChange={(e) => set('eligibility', e.target.value || null)} maxLength={1500} />
        </Field>
        <Field label="Details" hint={copy.detailsHint}>
          <Textarea rows={3} value={text('details')} onChange={(e) => set('details', e.target.value || null)} maxLength={2500} />
        </Field>

        <div className="space-y-1.5">
          <span className="text-[0.8125rem] font-medium text-muted">Picture</span>
          <div className="flex gap-3">
            <SafeImg src={f.image_url ?? undefined} className="h-20 w-32 shrink-0 rounded-lg border border-line-soft object-cover" />
            <div className="min-w-0 flex-1 space-y-2">
              <div className="flex gap-2">
                <Input type="url" aria-label="Picture web address" value={text('image_url')} onChange={(e) => set('image_url', e.target.value || null)} placeholder="Picture web address, or upload one" />
                <input
                  ref={fileRef}
                  type="file"
                  accept="image/jpeg,image/png,image/webp,image/gif"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    e.target.value = ''
                    if (file) upload.mutate(file)
                  }}
                />
                <Button
                  type="button"
                  variant="outline"
                  loading={upload.isPending}
                  icon={<ImagePlus className="size-4" />}
                  onClick={() => fileRef.current?.click()}
                  tip={{ title: 'Upload a picture', description: 'Use your own photo or one the organizer sent you. Big photos are shrunk first.' }}
                >
                  Upload
                </Button>
              </div>
              <Input aria-label="Picture credit" value={text('image_credit')} onChange={(e) => set('image_credit', e.target.value || null)} placeholder="Credit: who took or owns the picture" maxLength={300} />
              {f.image_credit?.includes('check you may use it') && (
                <p className="text-xs text-accent">This picture comes from the page. Make sure Potomac24 may use it before publishing.</p>
              )}
            </div>
          </div>
        </div>

        <Field label="Found on" hint="The page this came from.">
          <div className="flex gap-2">
            <Input type="url" value={text('source_url')} onChange={(e) => set('source_url', e.target.value || null)} placeholder="https://" />
            {f.source_url && isWebLink(f.source_url) && (
              <a href={f.source_url} target="_blank" rel="noreferrer" aria-label="Open the page" className="grid size-10 shrink-0 place-items-center rounded-lg border border-line text-muted hover:text-ink">
                <Link2 className="size-4" />
              </a>
            )}
          </div>
        </Field>
      </div>

      <div className="border-t border-line-soft px-6 py-4">
        {error && (
          <p className="mb-3 flex gap-2 text-sm text-danger" role="alert">
            <CircleAlert className="mt-0.5 size-4 shrink-0" />
            {error}
          </p>
        )}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:items-center">
          {editing && (
            <Button type="button" variant="danger" loading={remove.isPending} icon={<Trash2 className="size-4" />} onClick={askDelete} className="sm:mr-auto">
              Delete
            </Button>
          )}
          <Button type="button" variant="ghost" onClick={onCancel} className={editing ? '' : 'sm:ml-auto'}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={save.isPending} tip={{ title: editing ? 'Save changes' : 'Save', description: STATUS_COPY[f.status].help }}>
            {editing ? 'Save changes' : f.status === 'approved' ? 'Save as live' : f.status === 'review' ? 'Save to review later' : 'Save as hidden'}
          </Button>
        </div>
      </div>
    </form>
  )
}

function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: { value: T; label: string; title?: string }[]
  onChange: (v: T) => void
}) {
  return (
    <div className="space-y-1.5">
      <span className="text-[0.8125rem] font-medium text-muted">{label}</span>
      <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line bg-panel-2/60 p-0.5">
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            title={o.title}
            onClick={() => onChange(o.value)}
            className={clsx(
              'h-8 flex-1 rounded-md px-2 text-[0.8125rem] transition-colors',
              value === o.value ? 'bg-panel font-medium text-ink shadow-sm' : 'text-muted hover:text-ink',
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  )
}
