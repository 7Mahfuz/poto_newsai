import { useMutation } from '@tanstack/react-query'
import { clsx } from 'clsx'
import {
  ArrowLeft, ArrowRight, CircleCheck, Download, ExternalLink, FileSpreadsheet, MapPin, Newspaper, Pencil, Plus, RefreshCw, RotateCcw, Search, Trash2, X,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Field, Input, Select, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { ago, plural } from '../lib/format'
import { CHANNELS, LEVEL, LINK_LABEL, LINK_ORDER, STATUS, STATUS_ORDER } from '../lib/potomac24'
import type { CapabilityLevel, OrgGroup, OrgInput, OrgLinkKind, OrgStatus, SourceList, SourceListOrg } from '../lib/types'

export function StatusBadge({ status }: { status: OrgStatus }) {
  return (
    <span className={clsx('rounded-md border px-1.5 py-0.5 font-condensed text-[0.6875rem] uppercase tracking-wide', STATUS[status].tone)}>
      {STATUS[status].label}
    </span>
  )
}

export function LevelIcon({ level, small }: { level: CapabilityLevel; small?: boolean }) {
  const { icon: Icon, tone } = LEVEL[level]
  return (
    <span className={clsx('inline-grid place-items-center rounded-md', small ? 'size-5' : 'size-6', tone)}>
      <Icon className={small ? 'size-3' : 'size-3.5'} strokeWidth={2.5} />
    </span>
  )
}

/** Summary of an organization's feeds from their last scan. */
function healthOf(org: SourceListOrg) {
  const checked = org.feeds.filter((f) => f.health)
  if (!org.feeds.length) return { text: 'No readable feed', tone: 'text-faint', title: undefined, when: null as string | null }
  if (!checked.length) return { text: 'Not scanned yet', tone: 'text-faint', title: 'Scan the news or press "Re-check now" to test its feeds.', when: null }
  const failing = checked.filter((f) => !f.health!.ok)
  const items = checked.reduce((n, f) => n + (f.health!.ok ? f.health!.count : 0), 0)
  const when = checked.map((f) => f.health!.checked_at).sort().at(-1)!
  const title = failing.map((f) => `${f.label}: ${f.health!.error ?? 'failed'}`).join('\n') || undefined
  if (failing.length === checked.length)
    return { text: checked.length === 1 ? 'Feed failing' : `All ${checked.length} feeds failing`, tone: 'text-danger', title, when }
  if (failing.length) return { text: `${failing.length} of ${checked.length} feeds failing · ${plural(items, 'item')}`, tone: 'text-warning', title, when }
  return { text: plural(items, 'item'), tone: 'text-success', title, when }
}

const GROUP_LABEL: Record<OrgGroup, string> = { core: 'Potomac24 list', companies: 'Covered companies' }

const CSV_COLUMNS = ['#', 'Name', 'List', 'Type', 'Status', 'Note', ...LINK_ORDER.map((k) => LINK_LABEL[k]), 'Potomac24 story', 'Readable feeds', 'Following', 'Last scan', 'Last scanned']

function downloadCsv(all: SourceListOrg[], shown: SourceListOrg[], filename: string) {
  const cell = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`
  const rows = shown.map((o) => {
    const h = healthOf(o)
    return [
      all.indexOf(o) + 1, o.name, GROUP_LABEL[o.group], o.org_type, STATUS[o.status].label, o.note,
      ...LINK_ORDER.map((k) => o.links[k] ?? ''),
      o.coverage_url ?? '',
      o.feeds.length, o.feeds.filter((f) => f.added).length, h.text, h.when ? new Date(h.when).toLocaleString() : '',
    ]
  })
  // The BOM makes Excel open the file as UTF-8 (names with accents, the · separator).
  const csv = '﻿' + [CSV_COLUMNS, ...rows].map((r) => r.map(cell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const a = Object.assign(document.createElement('a'), { href: url, download: filename })
  a.click()
  URL.revokeObjectURL(url)
}

const toBase64 = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(String(r.result))
    r.onerror = () => reject(new Error('The file could not be read.'))
    r.readAsDataURL(file)
  })

/**
 * The Potomac24 organization list: every organization with its type, links, readiness, what each channel
 * allows and what its feeds returned last time. Organizations can be added, edited, removed or imported
 * from the spreadsheet here; following feeds happens in the page's setup section.
 */
export function SourceListDialog({
  open,
  onClose,
  data,
  onChanged,
  onShowFeeds,
}: {
  open: boolean
  onClose: () => void
  data: SourceList
  /** Reload the list after an edit, import or re-check. */
  onChanged: () => void
  /** Close the dialog and jump to this organization's feeds on the page. */
  onShowFeeds: (orgId: string) => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const confirm = useConfirm()
  const [query, setQuery] = useState('')
  const [status, setStatus] = useState<OrgStatus | 'all'>('all')
  const [group, setGroup] = useState<OrgGroup | 'all'>('all')
  const [editing, setEditing] = useState<SourceListOrg | 'new' | null>(null)

  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])

  const close = () => {
    setEditing(null)
    onClose()
  }

  const recheck = useMutation({
    mutationFn: api.recheckPotomac24,
    onSuccess: (r) => {
      const changed = r.changes.map((c) => `${c.name}: ${STATUS[c.from].label} → ${STATUS[c.to].label}`)
      toast.success(`Checked ${plural(r.feeds_ok + r.feeds_failed, 'feed')}: ${r.feeds_ok} working, ${r.feeds_failed} failing`, {
        description: changed.length ? changed.join('\n') : 'No organization changed status.',
      })
    },
    onError: (e: Error) => toast.error("The re-check didn't finish", { description: e.message }),
    onSettled: onChanged,
  })

  const importSheet = useMutation({
    mutationFn: async (file: File) => api.importPotomac24(file.name, await toBase64(file)),
    onSuccess: (r) => {
      const parts = [
        r.added.length && `Added ${r.added.join(', ')}.`,
        r.updated.length && `Updated links for ${r.updated.join(', ')}.`,
        r.unchanged && `${plural(r.unchanged, 'organization')} already up to date.`,
      ].filter(Boolean)
      toast.success(`Read ${plural(r.rows, 'row')} into the ${r.group === 'companies' ? 'covered companies' : 'Potomac24 list'}`, {
        description: parts.join(' '),
      })
      if (r.group === 'companies') setGroup('companies')
    },
    onError: (e: Error) => toast.error("The spreadsheet wasn't imported", { description: e.message }),
    onSettled: onChanged,
  })

  const remove = useMutation({
    mutationFn: (org: SourceListOrg) => api.deleteOrg(org.id),
    onSuccess: (_, org) => toast.success(`Removed ${org.name} from the list`),
    onError: (e: Error) => toast.error("It wasn't removed", { description: e.message }),
    onSettled: onChanged,
  })

  const reset = useMutation({
    mutationFn: api.resetPotomac24,
    onSuccess: () => toast.success('Back to the original Potomac24 list'),
    onError: (e: Error) => toast.error("The list wasn't reset", { description: e.message }),
    onSettled: onChanged,
  })

  async function askRemove(org: SourceListOrg) {
    const following = org.feeds.filter((f) => f.added).length
    const ok = await confirm({
      title: `Remove ${org.name} from the list?`,
      body: (
        <p>
          It will no longer appear in Potomac24 news scans.
          {following > 0 && ` The ${plural(following, 'feed')} you follow stay on the Sources page until you remove them there.`}
        </p>
      ),
      confirmLabel: 'Remove',
      tone: 'danger',
    })
    if (ok) remove.mutate(org)
  }

  async function askReset() {
    const ok = await confirm({
      title: 'Go back to the original list?',
      body: <p>Organizations you added, edits and spreadsheet imports are discarded. The list returns to the one NewsAI shipped with. Feeds you follow are not affected.</p>,
      confirmLabel: 'Reset list',
      tone: 'danger',
    })
    if (ok) reset.mutate()
  }

  const orgs = data.organizations
  const companyCount = orgs.filter((o) => o.group === 'companies').length
  const inGroup = orgs.filter((o) => group === 'all' || o.group === group)
  const q = query.trim().toLowerCase()
  const shown = inGroup.filter(
    (o) =>
      (status === 'all' || o.status === status) &&
      (!q || o.name.toLowerCase().includes(q) || o.org_type.toLowerCase().includes(q) || Object.values(o.links).some((u) => u?.toLowerCase().includes(q))),
  )
  const count = (s: OrgStatus) => inGroup.filter((o) => o.status === s).length
  const busy = recheck.isPending || importSheet.isPending || reset.isPending

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        if (editing) setEditing(null)
        else close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget && !editing) close() // click on the backdrop
      }}
      aria-labelledby="source-list-title"
      className="m-auto h-[min(52rem,calc(100dvh-2rem))] w-[min(64rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      {open && editing ? (
        <OrgForm
          org={editing === 'new' ? null : editing}
          newsletterEnabled={data.newsletter_enabled}
          onCancel={() => setEditing(null)}
          onSaved={() => {
            setEditing(null)
            onChanged()
          }}
        />
      ) : open ? (
        <div className="flex h-full flex-col">
          <div className="border-b border-line-soft px-4 pb-4 pt-5 sm:px-6">
            <div className="flex items-start gap-3">
              <div className="min-w-0 flex-1">
                <h2 id="source-list-title" className="display text-xl font-semibold leading-tight">Potomac24 source list</h2>
                <p className="mt-1 text-sm text-muted">
                  {plural(orgs.length, 'organization')} we watch for news, with their links, what we can read from each and how their feeds did last time.
                </p>
              </div>
              <Tip tip={{ title: 'Close list', description: 'Return to the Potomac24 news scan page.', shortcut: 'Esc' }}>
                <button aria-label="Close" onClick={close} className="rounded-lg p-1.5 text-faint hover:bg-panel-2 hover:text-ink">
                  <X className="size-5" />
                </button>
              </Tip>
            </div>

            <div className="mt-4 flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="primary"
                icon={<Plus className="size-4" />}
                tip={{ title: 'Add organization', description: 'Add a new organization and generate starter feeds for it.' }}
                onClick={() => setEditing('new')}
              >
                Add organization
              </Button>
              <Button
                size="sm"
                icon={<FileSpreadsheet className="size-4" />}
                loading={importSheet.isPending}
                disabled={busy}
                onClick={() => fileRef.current?.click()}
                tip={{
                  title: 'Import spreadsheet',
                  description: 'Add organizations from the Potomac24 list or the covered-companies Excel sheet. Missing links are filled in; nothing is overwritten or deleted.',
                }}
                disabledReason={busy ? 'Wait for the current action to finish.' : undefined}
              >
                Import spreadsheet
              </Button>
              <input
                ref={fileRef}
                type="file"
                accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  e.target.value = ''
                  if (f) importSheet.mutate(f)
                }}
              />
              <Button
                size="sm"
                icon={<RefreshCw className="size-4" />}
                loading={recheck.isPending}
                disabled={busy}
                onClick={() => recheck.mutate()}
                tip={{
                  title: 'Re-check every feed now',
                  description: "Test every feed now and update each organization's status. Takes up to a minute. Also runs every Monday.",
                }}
                disabledReason={busy ? 'Wait for the current action to finish.' : undefined}
              >
                {recheck.isPending ? 'Checking every feed…' : 'Re-check now'}
              </Button>
              <Button
                size="sm"
                icon={<Download className="size-4" />}
                disabled={!shown.length}
                onClick={() => downloadCsv(orgs, shown, `potomac24-sources-${new Date().toISOString().slice(0, 10)}.csv`)}
                tip={{
                  title: 'Download CSV',
                  description: shown.length === orgs.length ? 'Download the whole list (opens in Excel).' : `Download the ${shown.length} organizations shown (opens in Excel).`,
                }}
                disabledReason={!shown.length ? 'No organizations match the current filter.' : undefined}
              >
                Download CSV
              </Button>
              {data.edited && (
                <Button
                  size="sm"
                  variant="ghost"
                  icon={<RotateCcw className="size-4" />}
                  loading={reset.isPending}
                  disabled={busy}
                  onClick={askReset}
                  tip={{ title: 'Reset to original list', description: 'Discard edits and imports and restore the original Potomac24 list.' }}
                  disabledReason={busy ? 'Wait for the current action to finish.' : undefined}
                  className="sm:ml-auto"
                >
                  Reset to original
                </Button>
              )}
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <div className="relative min-w-48 flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
                <Input
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search by name, type or website"
                  aria-label="Search organizations"
                  className="h-9 pl-9"
                />
              </div>
              <div className="flex flex-wrap gap-1.5">
                <Chip active={status === 'all'} onClick={() => setStatus('all')} label="All" count={inGroup.length} tip="Show organizations of every readiness status." />
                {STATUS_ORDER.filter((s) => count(s)).map((s) => (
                  <Chip key={s} active={status === s} onClick={() => setStatus(s)} label={STATUS[s].label} count={count(s)} tip={data.status_legend[s]} />
                ))}
              </div>
            </div>
            {companyCount > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-line-soft pt-3" role="group" aria-label="Which list">
                <span className="mr-1 text-xs text-faint">List:</span>
                <Chip active={group === 'all'} onClick={() => setGroup('all')} label="Both" count={orgs.length} tip="Show both Potomac24 watchlist and covered companies." />
                <Chip active={group === 'core'} onClick={() => setGroup('core')} label="Potomac24 list" count={orgs.length - companyCount} tip="The organizations Potomac24 watches for news." />
                <Chip active={group === 'companies'} onClick={() => setGroup('companies')} label="Covered companies" count={companyCount} tip="Companies Potomac24 has written about (second spreadsheet)." />
              </div>
            )}
            {status !== 'all' && <p className="mt-2 text-xs text-muted">{data.status_legend[status]}</p>}
          </div>

          <div className="flex-1 overflow-y-auto">
            {shown.length ? (
              <ul className="divide-y divide-line-soft">
                {shown.map((o) => (
                  <OrgRow
                    key={o.id}
                    org={o}
                    n={orgs.indexOf(o) + 1}
                    onShowFeeds={onShowFeeds}
                    onEdit={() => setEditing(o)}
                    onRemove={() => askRemove(o)}
                    removing={remove.isPending && remove.variables?.id === o.id}
                  />
                ))}
              </ul>
            ) : (
              <div className="px-6 py-16 text-center text-sm text-muted">
                No organization matches{q ? ` "${query.trim()}"` : ''}.{' '}
                <Tip tip={{ title: 'Clear filters', description: 'Reset the search box, status filter, and list selection.' }}>
                  <button onClick={() => { setQuery(''); setStatus('all'); setGroup('all') }} className="font-medium text-accent hover:underline">Clear filters</button>
                </Tip>
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-3 font-condensed text-xs text-faint sm:px-6">
            <span className="flex items-center gap-1.5"><MapPin className="size-3.5" /> {data.region}</span>
            <Tip tip={{ title: 'Schedule', description: 'Statuses are re-checked every Monday, or when you press Re-check now.' }}>
              <span>Checked {data.checked_on}</span>
            </Tip>
            <Tip tip={{ title: 'Source list origin', description: data.origin }}>
              <span className="truncate">{data.edited ? 'Edited in NewsAI' : `From ${data.origin.split('/').pop()}`}</span>
            </Tip>
            <span className="hidden items-center gap-2 md:flex">
              {(Object.keys(LEVEL) as CapabilityLevel[]).map((l) => (
                <span key={l} className="flex items-center gap-1"><LevelIcon level={l} small /> {LEVEL[l].label}</span>
              ))}
            </span>
            <Button
              size="sm"
              variant="ghost"
              className="ml-auto"
              tip={{ title: 'Close dialog', description: 'Return to Potomac24 news.' }}
              onClick={close}
            >
              Close
            </Button>
          </div>
        </div>
      ) : null}
    </dialog>
  )
}

function OrgRow({
  org, n, onShowFeeds, onEdit, onRemove, removing,
}: { org: SourceListOrg; n: number; onShowFeeds: (id: string) => void; onEdit: () => void; onRemove: () => void; removing: boolean }) {
  const following = org.feeds.filter((f) => f.added).length
  const h = healthOf(org)
  return (
    <li className="group flex flex-col gap-2 px-4 py-3.5 sm:flex-row sm:items-start sm:gap-4 sm:px-6">
      <span className="hidden w-6 shrink-0 pt-0.5 text-right font-condensed text-xs text-faint sm:block">{n}</span>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{org.name}</span>
          <StatusBadge status={org.status} />
        </div>
        <p className="font-condensed text-[0.6875rem] uppercase tracking-wide text-faint">
          {org.org_type}{org.group === 'companies' && ' · covered company'}
        </p>
        <p className="mt-1 text-sm text-muted">{org.note}</p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          {LINK_ORDER.filter((k) => org.links[k]).map((k) => (
            <Tip key={k} tip={{ title: `${org.name} · ${LINK_LABEL[k]}`, description: org.links[k] }}>
              <a
                href={org.links[k]}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-line-soft px-2 py-1 text-xs text-muted transition-colors hover:border-accent/40 hover:text-accent"
              >
                {LINK_LABEL[k]} <ExternalLink className="size-3" />
              </a>
            </Tip>
          ))}
          {org.coverage_url && (
            <Tip tip={{ title: 'Potomac24 coverage', description: org.coverage_url }}>
              <a
                href={org.coverage_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded-md border border-accent/30 px-2 py-1 text-xs text-accent transition-colors hover:bg-accent/10"
              >
                <Newspaper className="size-3" /> Our story
              </a>
            </Tip>
          )}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1" aria-label="What we can read from each channel">
          {CHANNELS.map((c) => {
            const cap = org.capabilities[c.key]
            if (!cap) return null
            return (
              <Tip key={c.key} tip={{ title: `${c.label}: ${LEVEL[cap.level].label}`, description: cap.note }}>
                <span className="flex items-center gap-1 pr-1.5 text-[0.6875rem] text-faint">
                  <LevelIcon level={cap.level} small />
                  <span className="hidden lg:inline">{c.label}</span>
                </span>
              </Tip>
            )
          })}
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 sm:w-48 sm:flex-col sm:items-end sm:gap-1.5">
        {h.title ? (
          <Tip tip={{ title: h.text, description: h.title }}>
            <span className={clsx('text-sm', h.tone)}>{h.text}</span>
          </Tip>
        ) : (
          <span className={clsx('text-sm', h.tone)}>{h.text}</span>
        )}
        {h.when && (
          <Tip tip={{ title: 'Last scanned', description: new Date(h.when).toLocaleString() }}>
            <span className="text-[0.6875rem] text-faint">scanned {ago(h.when)}</span>
          </Tip>
        )}
        <span className="text-xs text-muted">{org.feeds.length ? plural(org.feeds.length, 'readable feed') : ''}</span>
        {following > 0 && (
          <span className="inline-flex items-center gap-1 text-xs text-success"><CircleCheck className="size-3.5" /> Following {following}</span>
        )}
        {org.feeds.length > 0 && (
          <Tip tip={{ title: 'Test or follow feeds', description: 'Jump to this organization’s feed cards to preview or follow them.' }}>
            <button onClick={() => onShowFeeds(org.id)} className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              Test or follow <ArrowRight className="size-3" />
            </button>
          </Tip>
        )}
        <div className="flex gap-1">
          <Tip tip={{ title: `Edit ${org.name}`, description: 'Update organization links, newsletter sender, status, or notes.' }}>
            <button onClick={onEdit} aria-label={`Edit ${org.name}`} className="rounded-md p-1.5 text-faint hover:bg-panel-2 hover:text-ink">
              <Pencil className="size-3.5" />
            </button>
          </Tip>
          <Tip
            disabled={removing}
            tip={{
              title: `Remove ${org.name}`,
              description: 'Remove this organization from the Potomac24 scan list.',
              disabledReason: 'Removing…',
            }}
          >
            <button
              onClick={onRemove}
              disabled={removing}
              aria-label={`Remove ${org.name}`}
              className="rounded-md p-1.5 text-faint hover:bg-danger/10 hover:text-danger disabled:opacity-50"
            >
              <Trash2 className="size-3.5" />
            </button>
          </Tip>
        </div>
      </div>
    </li>
  )
}

/** "https://www.tedcomd.com/" -> "tedcomd.com" (null while the address is incomplete). */
function siteDomain(url: string | undefined): string | null {
  try {
    return url ? new URL(url).hostname.replace(/^www\./, '') : null
  } catch {
    return null
  }
}

const LINK_HINT: Record<OrgLinkKind, string> = {
  website: 'NewsAI looks for its RSS feed or news page here.',
  events: 'Its events calendar or news page.',
  linkedin: 'Kept for reference: LinkedIn can only be followed by hand.',
  facebook: 'Kept for reference: Facebook can only be followed by hand.',
  youtube: 'Read automatically when a YouTube API key is set.',
}

function OrgForm({
  org, newsletterEnabled, onCancel, onSaved,
}: { org: SourceListOrg | null; newsletterEnabled: boolean; onCancel: () => void; onSaved: () => void }) {
  const [form, setForm] = useState<OrgInput>({
    name: org?.name ?? '',
    org_type: org?.org_type ?? '',
    links: { ...(org?.links ?? {}) },
    note: org?.note ?? '',
    status: org?.status,
    group: org?.group ?? 'core',
    newsletter_from: org?.newsletter_from ?? '',
  })
  const [errors, setErrors] = useState<Partial<Record<'name' | OrgLinkKind, string>>>({})

  const save = useMutation({
    mutationFn: (body: OrgInput) => (org ? api.updateOrg(org.id, body) : api.createOrg(body)),
    onSuccess: (saved) => {
      toast.success(org ? `Saved ${saved.name}` : `Added ${saved.name}`, {
        description: org ? undefined : `NewsAI made ${plural(saved.feeds.length, 'starter feed')} for it. Test them with "Test or follow".`,
      })
      onSaved()
    },
    onError: (e: Error) => toast.error(org ? "Changes weren't saved" : "It wasn't added", { description: e.message }),
  })

  function submit(e: FormEvent) {
    e.preventDefault()
    const errs: typeof errors = {}
    if (!form.name.trim()) errs.name = 'Enter the organization’s name.'
    const links: OrgInput['links'] = {}
    for (const k of LINK_ORDER) {
      const v = form.links[k]?.trim()
      if (!v) continue
      if (!/^https?:\/\/\S+\.\S+/i.test(v)) errs[k] = 'Use a full address starting with https://'
      else links[k] = v
    }
    setErrors(errs)
    if (Object.keys(errs).length) return
    save.mutate({
      ...form, name: form.name.trim(), org_type: form.org_type.trim(), note: form.note?.trim() || null,
      newsletter_from: form.newsletter_from?.trim() || null, links,
    })
  }

  return (
    <form onSubmit={submit} className="flex h-full flex-col">
      <div className="flex items-center gap-3 border-b border-line-soft px-4 py-4 sm:px-6">
        <Tip tip={{ title: 'Back to list', description: 'Return to the source list without saving changes.', shortcut: 'Esc' }}>
          <button type="button" onClick={onCancel} aria-label="Back to the list" className="rounded-lg p-1.5 text-faint hover:bg-panel-2 hover:text-ink">
            <ArrowLeft className="size-5" />
          </button>
        </Tip>
        <h2 id="source-list-title" className="display text-xl font-semibold leading-tight">{org ? `Edit ${org.name}` : 'Add an organization'}</h2>
      </div>
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-5 sm:px-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Name">
            <Input autoFocus value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} aria-invalid={!!errors.name} />
            {errors.name && <p className="mt-1 text-xs text-danger">{errors.name}</p>}
          </Field>
          <Field label="Type" hint="e.g. Venture, Higher Education, Online Media">
            <Input value={form.org_type} onChange={(e) => setForm({ ...form, org_type: e.target.value })} />
          </Field>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {LINK_ORDER.map((k) => (
            <Field key={k} label={LINK_LABEL[k]} hint={LINK_HINT[k]}>
              <Input
                type="url"
                inputMode="url"
                placeholder="https://"
                value={form.links[k] ?? ''}
                onChange={(e) => setForm({ ...form, links: { ...form.links, [k]: e.target.value } })}
                aria-invalid={!!errors[k]}
              />
              {errors[k] && <p className="mt-1 text-xs text-danger">{errors[k]}</p>}
            </Field>
          ))}
        </div>
        <Field
          label="Newsletter sender"
          hint={
            newsletterEnabled
              ? 'Domain or address its newsletters come from, e.g. tedcomd.com or news@tedco.md. Emails from it in the newsletter inbox become its news.'
              : 'Domain or address its newsletters come from. Saved now; it starts working once the newsletter inbox is set up (NEWSLETTER_IMAP_* on the server).'
          }
        >
          <Input
            value={form.newsletter_from ?? ''}
            onChange={(e) => setForm({ ...form, newsletter_from: e.target.value })}
            placeholder={siteDomain(form.links.website) ?? 'example.org'}
            maxLength={300}
          />
        </Field>
        <Field label="Note" hint="What to expect from them: how often they post, what to watch out for.">
          <Textarea rows={3} value={form.note ?? ''} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </Field>
        <Field label="List" hint="The Potomac24 list is scanned on every visit; covered companies only when you open their tab.">
          <Select
            value={form.group}
            onChange={(e) => setForm({ ...form, group: e.target.value as OrgGroup })}
            className="sm:max-w-xs"
            tip={{ title: 'Source list group', description: 'Choose whether this organization appears in the main Potomac24 list or Covered companies.' }}
          >
            <option value="core">Potomac24 list</option>
            <option value="companies">Covered companies</option>
          </Select>
        </Field>
        {org && (
          <Field label="Status" hint="Normally set by the weekly re-check. Change it by hand if you know better.">
            <Select
              value={form.status}
              onChange={(e) => setForm({ ...form, status: e.target.value as OrgStatus })}
              className="sm:max-w-xs"
              tip={{ title: 'Organization status', description: 'Override the automated readiness status.' }}
            >
              {STATUS_ORDER.map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
            </Select>
          </Field>
        )}
        {!org && (
          <p className="rounded-xl border border-dashed border-line px-4 py-3 text-sm text-muted">
            NewsAI will create starter feeds: its website (if you give one) and news about it from other outlets (Bing News).
            Both start as "Partial" until you test them.
          </p>
        )}
      </div>
      <div className="flex flex-col-reverse gap-2 border-t border-line-soft px-4 py-3 sm:flex-row sm:justify-end sm:px-6">
        <Button type="button" variant="ghost" tip={{ title: 'Cancel', description: 'Discard unsaved edits and return to the list.' }} onClick={onCancel}>Cancel</Button>
        <Button
          type="submit"
          variant="primary"
          loading={save.isPending}
          tip={{ title: org ? 'Save changes' : 'Add organization', description: org ? 'Save edits to this organization.' : 'Add this organization and generate starter feeds.' }}
        >
          {org ? 'Save changes' : 'Add organization'}
        </Button>
      </div>
    </form>
  )
}

function Chip({ active, onClick, label, count, tip }: { active: boolean; onClick: () => void; label: string; count: number; tip?: string }) {
  return (
    <Tip tip={tip ? { title: label, description: tip } : { title: label, description: `Show ${count} matching organization${count === 1 ? '' : 's'}.` }}>
      <button
        onClick={onClick}
        aria-pressed={active}
        className={clsx(
          'rounded-lg border px-2.5 py-1 text-[0.8125rem] transition-colors',
          active ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line-soft text-muted hover:border-line hover:text-ink',
        )}
      >
        {label} <span className="ml-0.5 font-condensed text-xs text-faint">{count}</span>
      </button>
    </Tip>
  )
}
