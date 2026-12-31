import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowUpRight, Building2, CircleCheck, EyeOff, FilePenLine, Landmark, Newspaper, Radar as RadarIcon, RefreshCw, RotateCcw, Search, Settings2,
  Sparkles, Users,
} from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, Field, Input, PageHeader, Select, Skeleton, Textarea, Toggle } from '../components/ui'
import { ago, friendlyAiError, plural } from '../lib/format'
import { STATE_NAME, radarApi } from '../lib/newsroom'
import type { RadarCheck, RadarQuery, RadarSettings, Signal, SignalStatus } from '../lib/newsroom'
import type { Tone } from '../lib/types'
import { Modal } from './workspace/shared'

const MAX_PICK = 6
const TABS: { key: SignalStatus; label: string; tip: string }[] = [
  { key: 'new', label: 'New', tip: 'Records nobody has acted on yet.' },
  { key: 'drafted', label: 'Written up', tip: 'Records a draft was written from.' },
  { key: 'dismissed', label: 'Dismissed', tip: 'Records you set aside. They are never suggested again.' },
]

function day(iso: string | null) {
  if (!iso) return 'date unknown'
  const d = new Date(`${iso}T12:00:00`)
  return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

/** A stable pseudo-random number per id, so blips stay put between renders. */
function hash(n: number) {
  const x = Math.sin(n * 9301 + 49297) * 233280
  return x - Math.floor(x)
}

function RadarScope({ items, checking }: { items: Signal[]; checking: boolean }) {
  const [now] = useState(() => Date.now())
  const blips = items.slice(0, 40).map((s) => {
    const ageDays = s.filed_on ? Math.max(0, (now - new Date(`${s.filed_on}T12:00:00`).getTime()) / 86_400_000) : 20
    const r = 14 + Math.min(1, ageDays / 21) * 32 // newest near the centre
    const a = hash(s.id) * Math.PI * 2
    const size = s.amount ? Math.min(12, 5 + Math.log10(Math.max(1, s.amount)) - 3) : 5
    return { s, x: 50 + Math.cos(a) * r, y: 50 + Math.sin(a) * r, size, delay: ((a / (Math.PI * 2)) * 4).toFixed(2) }
  })
  return (
    <div className="relative aspect-square w-full max-w-[260px] shrink-0 select-none" aria-hidden>
      <div className="absolute inset-0 rounded-full border border-success/30 bg-[radial-gradient(circle,color-mix(in_srgb,var(--c-success)_14%,transparent),transparent_70%)]" />
      {[0.66, 0.33].map((k) => (
        <div key={k} className="absolute rounded-full border border-success/20" style={{ inset: `${(1 - k) * 50}%` }} />
      ))}
      <div className="absolute inset-x-0 top-1/2 h-px bg-success/15" />
      <div className="absolute inset-y-0 left-1/2 w-px bg-success/15" />
      <div
        className={clsx('absolute inset-0 rounded-full animate-radar-sweep', checking && '[animation-duration:1.2s]')}
        style={{ background: 'conic-gradient(from 0deg, color-mix(in srgb, var(--c-success) 45%, transparent), transparent 22%)' }}
      />
      {blips.map(({ s, x, y, size, delay }) => (
        <span
          key={s.id}
          className={clsx('absolute rounded-full animate-blip', s.matched ? 'bg-warning' : 'bg-success')}
          style={{ left: `${x}%`, top: `${y}%`, width: size, height: size, animationDelay: `${delay}s` }}
        />
      ))}
      <span className="absolute left-1/2 top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-success" />
    </div>
  )
}

function CheckSummary({ check }: { check: RadarCheck | null }) {
  if (!check) return <p className="text-sm text-muted">Not checked yet. Press <b>Check now</b> to look back three weeks.</p>
  return (
    <div className="space-y-1 text-sm text-muted">
      <p>
        Last checked <b className="text-ink">{ago(check.at)}</b>: the past {plural(check.days, 'day')} in {check.states.map((s) => STATE_NAME[s] ?? s).join(', ')}.
      </p>
      <p>
        {plural(check.form_d_found, 'funding filing')} and {plural(check.awards_found, 'federal award')} found ·{' '}
        <b className="text-ink">{check.added} new</b>
        {check.matched > 0 && <> · <span className="text-warning">{check.matched} you've covered before</span></>}
      </p>
      {check.errors.length > 0 && (
        <Tip tip={{ title: 'Some records could not be read', description: check.errors.join(' · ') }}>
          <p className="w-fit cursor-help text-xs text-danger underline decoration-dotted">{plural(check.errors.length, 'problem')} during the check</p>
        </Tip>
      )}
    </div>
  )
}

function SignalCard({
  s,
  picked,
  onPick,
  onWrite,
  onStatus,
  busy,
}: {
  s: Signal
  picked: boolean
  onPick: () => void
  onWrite: () => void
  onStatus: (status: SignalStatus) => void
  busy: boolean
}) {
  const d = s.details ?? {}
  const award = s.kind === 'award'
  const people = d.people ?? []
  const stories = (s.matched ?? []).filter((m) => m.kind === 'story')
  const org = (s.matched ?? []).find((m) => m.kind === 'org')
  return (
    <Card className={clsx('group relative overflow-hidden p-5 transition-shadow hover:shadow-[0_10px_30px_-18px_var(--c-ink)]', picked && 'ring-2 ring-accent')}>
      <div className="flex items-start gap-4">
        {s.status === 'new' && (
          <Tip tip={{ title: picked ? 'Untick' : 'Tick for a roundup', description: `Tick up to ${MAX_PICK} records to write one roundup story about them.` }}>
            <input type="checkbox" checked={picked} onChange={onPick} aria-label={`Pick ${s.company}`} className="mt-1.5 size-4 accent-[var(--c-accent)]" />
          </Tip>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2 font-condensed text-xs uppercase tracking-wide">
            <span className={clsx('inline-flex items-center gap-1 rounded-pill px-2 py-0.5', award ? 'bg-info/12 text-info' : 'bg-success/12 text-success')}>
              {award ? <Landmark className="size-3" /> : <Building2 className="size-3" />}
              {award ? `${d.program ?? 'SBIR'} award${d.phase ? ` · Phase ${d.phase}` : ''}` : s.is_amendment ? 'SEC filing · update' : 'SEC funding filing'}
            </span>
            <span className="text-faint">{[s.city, s.state].filter(Boolean).join(', ')} · {award ? 'starts' : 'filed'} {day(s.filed_on)}</span>
            {(stories.length > 0 || org) && (
              <Tip
                tip={{
                  title: 'Potomac24 knows this company',
                  description: [org && `On your ${org.group === 'companies' ? 'covered-companies' : 'organization'} list.`, ...stories.map((m) => `Story: “${m.name}”`)].filter(Boolean).join(' '),
                }}
              >
                <span className="inline-flex cursor-help items-center gap-1 bg-warning px-2 py-0.5 text-panel">
                  <Sparkles className="size-3" /> covered before
                </span>
              </Tip>
            )}
          </div>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
            {s.amount_text && <span className="display text-3xl font-bold tracking-tight text-ink">{s.amount_text}</span>}
            <h3 className="min-w-0 text-base font-semibold leading-snug">{s.company}</h3>
          </div>
          <p className="mt-1 text-sm text-muted">{s.title}</p>
          <dl className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-muted">
            {award ? (
              <>
                {(d.sub_agency || d.agency) && <div><dt className="inline text-faint">Agency </dt><dd className="inline">{d.sub_agency ?? d.agency}</dd></div>}
                {d.description && <div className="w-full"><dt className="sr-only">Description</dt><dd className="line-clamp-2">{d.description}</dd></div>}
              </>
            ) : (
              <>
                {d.industry && <div><dt className="inline text-faint">Industry </dt><dd className="inline">{d.industry}</dd></div>}
                {d.securities && d.securities.length > 0 && <div><dt className="inline text-faint">Selling </dt><dd className="inline">{d.securities.join(', ')}</dd></div>}
                {d.investors ? <div><dt className="inline text-faint">Investors so far </dt><dd className="inline">{d.investors}</dd></div> : null}
                {d.year_incorporated && <div><dt className="inline text-faint">Founded </dt><dd className="inline">{d.year_incorporated}</dd></div>}
              </>
            )}
          </dl>
          {people.length > 0 && (
            <p className="mt-2 flex items-start gap-1.5 text-xs text-muted">
              <Users className="mt-0.5 size-3.5 shrink-0 text-faint" />
              <span>{people.slice(0, 4).map((p) => `${p.name} (${p.roles.join(', ').toLowerCase()})`).join(' · ')}{people.length > 4 && ` · +${people.length - 4} more`}</span>
            </p>
          )}
          {s.article_id && (
            <Link to={`/review/${s.article_id}`} className="mt-3 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline">
              <Newspaper className="size-4" /> Open the draft{s.article_status ? ` (${s.article_status === 'draft' ? 'in review' : s.article_status})` : ''}
            </Link>
          )}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line-soft pt-3">
        {s.status === 'new' && (
          <Button size="sm" variant="primary" icon={<FilePenLine className="size-3.5" />} onClick={onWrite} tip={{ title: 'Write a news brief', description: 'The AI writes a short story from this record only, attributed to the filing or award. It lands in the Potomac24 News Review.', effect: 'ai' }}>
            Write story
          </Button>
        )}
        <a href={s.url} target="_blank" rel="noreferrer" className="inline-flex h-8 items-center gap-1.5 rounded-lg px-3 font-condensed text-sm font-semibold text-muted hover:bg-panel-2 hover:text-ink">
          {award ? 'Award record' : 'Filing on sec.gov'} <ArrowUpRight className="size-3.5" />
        </a>
        <span className="flex-1" />
        {s.status === 'new' ? (
          <Button size="sm" variant="ghost" icon={<EyeOff className="size-3.5" />} disabled={busy} onClick={() => onStatus('dismissed')} tip={{ title: 'Not news', description: 'Set it aside. It moves to Dismissed and is never suggested again.' }}>
            Dismiss
          </Button>
        ) : (
          <Button size="sm" variant="ghost" icon={<RotateCcw className="size-3.5" />} disabled={busy} onClick={() => onStatus('new')} tip={{ title: 'Move back to New', description: 'Put it back in the list of records to act on.' }}>
            Back to New
          </Button>
        )}
      </div>
    </Card>
  )
}

function SettingsDialog({ open, settings, onClose }: { open: boolean; settings: RadarSettings; onClose: () => void }) {
  const qc = useQueryClient()
  const [states, setStates] = useState<string[]>(settings.states)
  const [awards, setAwards] = useState(settings.awards)
  const save = useMutation({
    mutationFn: () => radarApi.saveSettings({ states, awards }),
    onSuccess: () => {
      toast.success('Saved', { description: 'The next check uses these settings.' })
      qc.invalidateQueries({ queryKey: ['radar'] })
      onClose()
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  return (
    <Modal open={open} title="What the radar watches" onClose={onClose}>
      <div className="space-y-5 p-5">
        <div>
          <p className="text-sm font-medium text-muted">States</p>
          <p className="text-xs text-faint">Companies whose main office is in these states.</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {Object.entries(STATE_NAME).map(([code, name]) => {
              const on = states.includes(code)
              return (
                <button
                  key={code}
                  type="button"
                  aria-pressed={on}
                  onClick={() => setStates(on ? states.filter((s) => s !== code) : [...states, code])}
                  className={clsx('rounded-pill border px-3 py-1 text-sm transition-colors', on ? 'border-accent bg-accent/10 text-accent' : 'border-line text-muted hover:border-faint')}
                >
                  {name}
                </button>
              )
            })}
          </div>
        </div>
        <label className="flex items-center justify-between gap-4">
          <span>
            <span className="block text-sm font-medium">Federal SBIR/STTR awards</span>
            <span className="block text-xs text-faint">Government research money for small businesses, from USAspending.gov.</span>
          </span>
          <Toggle checked={awards} onChange={setAwards} label="Federal awards" />
        </label>
        <p className="rounded-lg bg-panel-2 p-3 text-xs text-muted">
          The radar checks every 3 hours while the server is awake, and whenever you press Check now. SEC funding filings (Form D) are
          always on.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={save.isPending} disabled={!states.length} disabledReason="Pick at least one state" onClick={() => save.mutate()}>
            Save
          </Button>
        </div>
      </div>
    </Modal>
  )
}

function WriteDialog({ signals, onClose, onDone }: { signals: Signal[]; onClose: () => void; onDone: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [tone, setTone] = useState<Tone>('brief')
  const [note, setNote] = useState('')
  const roundup = signals.length > 1
  const write = useMutation({
    mutationFn: () => radarApi.write(signals.map((s) => s.id), tone, note.trim() || null),
    onSuccess: () => {
      toast.success('Writing started. Carry on with anything else.', {
        description: "It takes about a minute. You'll get a message when the draft is in the Potomac24 News Review.",
        action: { label: 'See progress', onClick: () => navigate('/queue') },
        duration: 8000,
      })
      qc.invalidateQueries({ queryKey: ['draft-jobs'] })
      qc.invalidateQueries({ queryKey: ['radar'] })
      onDone()
    },
    onError: (e: Error) => toast.error("Writing didn't start", { description: friendlyAiError(e.message) }),
  })
  return (
    <Modal open title={roundup ? `Write a roundup of ${signals.length} records` : 'Write a news brief'} onClose={() => !write.isPending && onClose()}>
      <div className="space-y-4 p-5">
        <p className="text-sm text-muted">
          The AI writes from the public record only: what the company reported or was awarded, attributed to the SEC or USAspending.
          It says “raised” only for money the filing reports as already sold, and never names investors the filing doesn't list.
        </p>
        <ul className="divide-y divide-line-soft rounded-xl border border-line-soft">
          {signals.map((s) => (
            <li key={s.id} className="px-3 py-2 text-sm">
              <span className="block truncate font-medium">{s.company}</span>
              <span className="block truncate text-xs text-faint">{s.title}</span>
            </li>
          ))}
        </ul>
        <Field label="Style">
          <Select value={tone} onChange={(e) => setTone(e.target.value as Tone)} disabled={write.isPending}>
            <option value="brief">Brief (250–350 words)</option>
            <option value="neutral">Neutral news story</option>
            <option value="explanatory">Explainer (why it matters)</option>
            <option value="detailed">Detailed (900–1,000 words)</option>
          </Select>
        </Field>
        <Field label="Note to the writer (optional)" hint="E.g. an angle, or what you know from your own reporting (it is used only as direction, not as fact).">
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={500} disabled={write.isPending} placeholder="Lead with what it means for Baltimore's AI scene" />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose} disabled={write.isPending}>Cancel</Button>
          <Button variant="primary" icon={<Sparkles className="size-4" />} loading={write.isPending} onClick={() => write.mutate()}>
            {roundup ? 'Write the roundup' : 'Write the story'}
          </Button>
        </div>
      </div>
    </Modal>
  )
}

export function Radar() {
  const qc = useQueryClient()
  const [tab, setTab] = useState<SignalStatus>('new')
  const [kind, setKind] = useState<RadarQuery['kind']>('all')
  const [state, setState] = useState('')
  const [search, setSearch] = useState('')
  const [funds, setFunds] = useState(false)
  const [realEstate, setRealEstate] = useState(false)
  const [known, setKnown] = useState(false)
  const [picked, setPicked] = useState<number[]>([])
  const [writing, setWriting] = useState<Signal[] | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const query: RadarQuery = { status: tab, kind, state: state || undefined, q: search.trim() || undefined, funds, real_estate: realEstate, matched_only: known }
  const list = useQuery({ queryKey: ['radar', query], queryFn: () => radarApi.list(query) })
  const items = useMemo(() => list.data?.items ?? [], [list.data])
  const refresh = () => qc.invalidateQueries({ queryKey: ['radar'] })

  const check = useMutation({
    mutationFn: () => radarApi.check(),
    onSuccess: (r) => {
      if (r.added) toast.success(`${plural(r.added, 'new record')} on the radar`, { description: r.matched ? `${r.matched} of them are companies you've covered before.` : 'Newest first below.' })
      else toast.info('Nothing new since the last check', { description: `Looked at ${plural(r.form_d_found, 'filing')} and ${plural(r.awards_found, 'award')}.` })
      if (r.errors.length) toast.warning('Some records could not be read', { description: r.errors[0] })
      setTab('new')
      refresh()
    },
    onError: (e: Error) => toast.error("The check didn't finish", { description: e.message }),
  })

  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: SignalStatus }) => radarApi.setStatus(id, status),
    onSuccess: (s) => {
      toast.success(s.status === 'dismissed' ? 'Dismissed' : 'Moved back to New', { description: s.company })
      setPicked((p) => p.filter((id) => id !== s.id))
      refresh()
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })

  const togglePick = (s: Signal) =>
    setPicked((p) => {
      if (p.includes(s.id)) return p.filter((id) => id !== s.id)
      if (p.length >= MAX_PICK) {
        toast.info(`A roundup covers up to ${MAX_PICK} records`, { description: 'Untick one to add another.' })
        return p
      }
      return [...p, s.id]
    })

  const counts = list.data?.counts
  const total = items.reduce((sum, s) => sum + (s.kind === 'form_d' && !s.is_fund ? s.details?.total_sold ?? 0 : 0), 0)
  const pickedSignals = items.filter((s) => picked.includes(s.id))

  return (
    <div>
      <PageHeader
        eyebrow="Newsroom · early signals"
        title={<span className="inline-flex items-center gap-3"><RadarIcon className="size-9 text-success" /> Scoop Radar</span>}
        actions={
          <>
            <Button icon={<Settings2 className="size-4" />} onClick={() => setSettingsOpen(true)} disabled={!list.data} tip={{ title: 'What to watch', description: 'States and kinds of records the radar checks.' }}>
              Settings
            </Button>
            <Button variant="primary" icon={<RefreshCw className={clsx('size-4', check.isPending && 'animate-spin')} />} loading={false} disabled={check.isPending} disabledReason="Checking… (about a minute)" onClick={() => check.mutate()} tip={{ title: 'Check now', description: 'Look for new SEC funding filings and federal awards since the last check (about 10–60 seconds).' }}>
              {check.isPending ? 'Checking…' : 'Check now'}
            </Button>
          </>
        }
      >
        Funding rounds and federal research awards in the region, from public records, often days before any press release.
      </PageHeader>

      <Card className="mb-6 flex flex-col items-center gap-6 p-6 sm:flex-row">
        <RadarScope items={items} checking={check.isPending} />
        <div className="min-w-0 flex-1 space-y-4">
          <CheckSummary check={list.data?.last_check ?? null} />
          <div className="grid grid-cols-3 gap-3">
            {[
              { n: counts?.new ?? 0, label: 'waiting for you' },
              { n: items.filter((s) => s.matched).length, label: 'companies you know' },
              { n: total ? `$${(total / 1_000_000).toFixed(total >= 10_000_000 ? 0 : 1)}M` : '—', label: 'raised (shown)' },
            ].map((s) => (
              <div key={s.label} className="rounded-xl bg-panel-2/70 px-3 py-2.5">
                <div className="display text-2xl font-bold">{s.n}</div>
                <div className="text-xs text-faint">{s.label}</div>
              </div>
            ))}
          </div>
          <p className="text-xs text-faint">
            <span className="mr-1 inline-block size-2 rounded-full bg-warning" /> amber blips are companies Potomac24 has covered before · newest records sit
            closest to the centre · bigger blips are bigger amounts
          </p>
        </div>
      </Card>

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex rounded-xl border border-line bg-panel p-1" role="tablist">
          {TABS.map((t) => (
            <Tip key={t.key} tip={{ title: t.label, description: t.tip }}>
              <button
                role="tab"
                aria-selected={tab === t.key}
                onClick={() => {
                  setTab(t.key)
                  setPicked([])
                }}
                className={clsx('rounded-lg px-3 py-1.5 text-sm transition-colors', tab === t.key ? 'bg-accent text-on-accent' : 'text-muted hover:text-ink')}
              >
                {t.label} <span className="font-condensed text-xs opacity-75">{counts?.[t.key] ?? 0}</span>
              </button>
            </Tip>
          ))}
        </div>
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
          <Input type="search" placeholder="Search companies" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" aria-label="Search companies" />
        </div>
        <Select value={kind} onChange={(e) => setKind(e.target.value as RadarQuery['kind'])} className="w-auto" aria-label="Kind of record">
          <option value="all">Filings and awards</option>
          <option value="form_d">SEC funding filings</option>
          <option value="award">Federal awards</option>
        </Select>
        <Select value={state} onChange={(e) => setState(e.target.value)} className="w-auto" aria-label="State">
          <option value="">All states</option>
          {Object.entries(STATE_NAME).map(([c, n]) => <option key={c} value={c}>{n}</option>)}
        </Select>
      </div>
      <div className="mb-5 flex flex-wrap items-center gap-x-6 gap-y-2 text-sm text-muted">
        <label className="flex items-center gap-2"><Toggle checked={known} onChange={setKnown} label="Only companies you know" /> Only companies you've covered</label>
        <label className="flex items-center gap-2"><Toggle checked={funds} onChange={setFunds} label="Show investment funds" tip={{ title: 'Investment funds', description: 'VC and private-equity funds raising money from their own investors. Occasionally news (a new local VC fund).' }} /> Show investment funds</label>
        <label className="flex items-center gap-2"><Toggle checked={realEstate} onChange={setRealEstate} label="Show real-estate deals" tip={{ title: 'Real-estate deals', description: 'Property investment vehicles (apartment buildings, offices). Hidden by default.' }} /> Show real-estate deals</label>
      </div>

      {picked.length > 0 && (
        <div className="sticky top-16 z-10 mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-accent/40 bg-panel/95 px-4 py-3 shadow-lg backdrop-blur">
          <CircleCheck className="size-5 text-accent" />
          <span className="text-sm">{plural(picked.length, 'record')} ticked</span>
          <span className="flex-1" />
          <Button size="sm" variant="ghost" onClick={() => setPicked([])}>Clear</Button>
          <Button size="sm" variant="primary" icon={<Sparkles className="size-3.5" />} onClick={() => setWriting(pickedSignals)} disabled={picked.length < 2} disabledReason="Tick at least two for a roundup, or use Write story on one card">
            Write a roundup
          </Button>
        </div>
      )}

      {list.isLoading ? (
        <div className="grid gap-4 xl:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-56" />)}</div>
      ) : list.isError ? (
        <Empty icon={<RadarIcon className="size-6" />} title="The radar couldn't load" action={<Button onClick={() => list.refetch()}>Try again</Button>}>
          {(list.error as Error).message}
        </Empty>
      ) : items.length === 0 ? (
        <Empty
          icon={<RadarIcon className="size-6" />}
          title={tab === 'new' ? (list.data?.last_check ? 'All caught up' : 'Nothing on the radar yet') : `Nothing ${tab === 'drafted' ? 'written up' : 'dismissed'} yet`}
          action={tab === 'new' && <Button variant="primary" onClick={() => check.mutate()} loading={check.isPending}>Check now</Button>}
        >
          {tab === 'new'
            ? 'Press Check now to look for funding filings and federal awards in the region. Filters above may also be hiding records.'
            : 'Records move here when you write them up or dismiss them.'}
        </Empty>
      ) : (
        <div className="grid items-start gap-4 xl:grid-cols-2">
          {items.map((s) => (
            <SignalCard
              key={s.id}
              s={s}
              picked={picked.includes(s.id)}
              onPick={() => togglePick(s)}
              onWrite={() => setWriting([s])}
              onStatus={(status) => setStatus.mutate({ id: s.id, status })}
              busy={setStatus.isPending}
            />
          ))}
        </div>
      )}

      {list.data && settingsOpen && <SettingsDialog open={settingsOpen} settings={list.data.settings} onClose={() => setSettingsOpen(false)} />}
      {writing && (
        <WriteDialog
          signals={writing}
          onClose={() => setWriting(null)}
          onDone={() => {
            setWriting(null)
            setPicked([])
          }}
        />
      )}
    </div>
  )
}
