/** The Maryland MedTech list in a popup: people and organizations with their links, and adding, editing or removing them. */
import { clsx } from 'clsx'
import { ArrowUpRight, Building2, Pencil, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { NewsCount } from '../components/NewsCount'
import { Tip } from '../components/Tooltip'
import { Button, Input, SafeImg, Skeleton } from '../components/ui'
import { host } from '../lib/format'
import { useMedtech } from '../lib/useMedtech'
import { LinkIcons, OrgDialog, PersonDialog, Progress } from './MarylandMedTech'
import { OrgForm, PersonForm } from './MedtechForms'
import { IconButton, Modal } from './workspace/shared'

type Kind = 'person' | 'org'

export function MedtechSourceList({ onClose }: { onClose: () => void }) {
  const { data, st } = useMedtech()
  const [tab, setTab] = useState<Kind>('person')
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<{ kind: Kind; id: number } | null>(null)
  const [form, setForm] = useState<{ kind: Kind; id?: number } | null>(null)

  const d = data.data
  const orgById = new Map((d?.orgs ?? []).map((o) => [o.id, o]))
  const q = search.trim().toLowerCase()
  const has = (...words: (string | null | undefined)[]) => words.join(' ').toLowerCase().includes(q)
  const people = (d?.people ?? []).filter((p) => has(p.name, p.credentials, p.role, orgById.get(p.org_id ?? -1)?.name, ...p.links.map((l) => l.url)))
  const orgs = (d?.orgs ?? []).filter((o) => has(o.name, o.website, o.description, ...o.links.map((l) => l.url)))
  const rows =
    tab === 'org'
      ? orgs.map((o) => ({ id: o.id, name: o.name, note: o.website ? host(o.website) : 'No website', img: o.logo_url, links: o.links, org: undefined }))
      : people.map((p) => ({ id: p.id, name: [p.name, p.credentials].filter(Boolean).join(', '), note: p.role ?? '', img: p.photo, links: p.links, org: orgById.get(p.org_id ?? -1) }))

  const person = open?.kind === 'person' ? d?.people.find((p) => p.id === open.id) : undefined
  const org = open?.kind === 'org' ? orgById.get(open.id) : undefined
  const busy = Boolean(st?.running)
  const saved = (kind: Kind) => (id: number) => {
    setForm(null)
    setTab(kind)
    setOpen({ kind, id }) // straight to its links, so more can be added
  }

  return (
    <>
      <Modal open wide title="Maryland MedTech source list" onClose={onClose}>
        <div className="min-h-[70dvh]">
          <div className="sticky top-0 z-10 space-y-3 border-b border-line-soft bg-panel px-5 py-4">
            <p className="text-sm text-muted">
              The leaders and organizations MedTech news comes from. Press a leader or their organization to see all its links and add more.{' '}
              <Link to="/maryland-medtech" onClick={onClose} className="inline-flex items-center gap-0.5 font-medium text-accent hover:underline">Full page <ArrowUpRight className="size-3.5" /></Link>
            </p>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="primary" icon={<Plus className="size-4" />} disabled={!d} onClick={() => setForm({ kind: 'person' })}>Add leader</Button>
              <Button size="sm" variant="primary" icon={<Plus className="size-4" />} disabled={!d} onClick={() => setForm({ kind: 'org' })}>Add organization</Button>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-xl border border-line p-1" role="tablist" aria-label="Which list">
                {([['person', 'Medtech Leaders', people.length], ['org', 'Organizations', orgs.length]] as const).map(([key, label, n]) => (
                  <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={clsx('rounded-lg px-3 py-1 text-sm transition-colors', tab === key ? 'bg-accent text-on-accent' : 'text-muted hover:text-ink')}>
                    {label} <span className="font-condensed text-xs opacity-75">{n}</span>
                  </button>
                ))}
              </div>
              <div className="relative min-w-48 flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
                <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search by name, role or link" aria-label="Search the list" className="pl-9" />
              </div>
            </div>
          </div>
          {st && (st.running || st.error || !!st.errors?.length) && <div className="px-5 pt-4 [&>*]:mb-0"><Progress status={st} /></div>}
          {data.isPending ? (
            <div className="space-y-3 p-5" aria-label="Loading the list">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-14" />)}</div>
          ) : !d ? (
            <div className="space-y-3 p-5 text-sm" role="alert">
              <p>The list didn't load: {data.error?.message}</p>
              <Button size="sm" loading={data.isFetching} onClick={() => data.refetch()}>Try again</Button>
            </div>
          ) : rows.length === 0 ? (
            <div className="px-5 py-14 text-center text-sm text-muted">
              {q ? (
                <>Nothing here matches “{search.trim()}”. <button type="button" onClick={() => setSearch('')} className="font-medium text-accent hover:underline">Clear search</button></>
              ) : tab === 'org' ? 'No organizations yet. Press Add organization to start the list.' : 'No leaders yet. Press Add leader to start the list.'}
            </div>
          ) : (
            <ul className="divide-y divide-line-soft">
              {rows.map((r) => (
                <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3 hover:bg-panel-2/50">
                  <div className="flex min-w-0 flex-1 items-center gap-4">
                    <button type="button" tabIndex={-1} aria-hidden onClick={() => setOpen({ kind: tab, id: r.id })} className="shrink-0">
                      {r.img || tab === 'person' ? (
                        <SafeImg src={r.img ?? undefined} alt="" className={tab === 'person' ? 'size-16 rounded-2xl object-cover' : 'size-10 rounded-lg bg-white object-contain'} />
                      ) : (
                        <span className="grid size-10 place-items-center rounded-lg bg-panel-2 text-faint"><Building2 className="size-4" /></span>
                      )}
                    </button>
                    <div className="min-w-0">
                      <button type="button" onClick={() => setOpen({ kind: tab, id: r.id })} className="block text-left text-sm font-semibold hover:text-accent">{r.name}</button>
                      {r.note && <p className="line-clamp-1 text-xs text-muted">{r.note}</p>}
                      {r.org && (
                        <Tip tip={{ title: r.org.name, description: 'Open this organization and all its links.' }}>
                          <button type="button" onClick={() => setOpen({ kind: 'org', id: r.org!.id })} className="mt-1 inline-flex items-center gap-1.5 text-left text-[0.8125rem] font-medium text-accent hover:underline">
                            <Building2 className="size-3.5 shrink-0" /> {r.org.name}
                          </button>
                        </Tip>
                      )}
                    </div>
                  </div>
                  <div className={clsx('order-last flex w-full flex-wrap items-center gap-x-4 gap-y-2 sm:order-none sm:w-auto sm:pl-0', tab === 'person' ? 'pl-20' : 'pl-14')}>
                    <NewsCount key={`${tab}-${r.id}`} kind={tab} id={r.id} name={r.name} />
                    <LinkIcons links={r.links} />
                  </div>
                  <IconButton label={`Edit ${r.name}`} onClick={() => setForm({ kind: tab, id: r.id })}><Pencil className="size-3.5" /></IconButton>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Modal>

      {d && form?.kind === 'person' && <PersonForm person={d.people.find((p) => p.id === form.id)} data={d} onClose={() => setForm(null)} onSaved={saved('person')} />}
      {d && form?.kind === 'org' && <OrgForm org={form.id ? orgById.get(form.id) : undefined} onClose={() => setForm(null)} onSaved={saved('org')} />}
      {person && !form && (
        <PersonDialog key={person.id} person={person} org={orgById.get(person.org_id ?? -1)} section={d?.sections.find((s) => s.key === person.section)?.title} busy={busy}
          onClose={() => setOpen(null)} onOrg={(id) => setOpen({ kind: 'org', id })} onEdit={() => setForm({ kind: 'person', id: person.id })} />
      )}
      {org && !form && (
        <OrgDialog key={org.id} org={org} people={d?.people.filter((p) => p.org_id === org.id) ?? []} busy={busy}
          onClose={() => setOpen(null)} onPerson={(id) => setOpen({ kind: 'person', id })} onEdit={() => setForm({ kind: 'org', id: org.id })} />
      )}
    </>
  )
}
