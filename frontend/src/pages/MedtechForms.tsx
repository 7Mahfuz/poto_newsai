/** Maryland MedTech: the forms to add or edit a person or an organization. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ImagePlus, Plus, X } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'
import { Button, Field, Input, SafeImg, Select, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { prepareImage, toBase64 } from '../lib/files'
import { medtechApi } from '../lib/medtech'
import type { LinkKind, MedtechLink, MedtechOrg, MedtechOverview, MedtechPerson } from '../lib/medtech'
import { Modal } from './workspace/shared'

const NEW = 'new'
const KEY = ['medtech']

/** Saved, but reading couldn't start (an update is running): say so without calling the save a failure. */
async function readNow(kind: 'people' | 'orgs', id: number, qc: ReturnType<typeof useQueryClient>) {
  try {
    qc.setQueryData([...KEY, 'status'], await medtechApi.read(kind, id))
  } catch (e) {
    toast.info('Saved, but not read yet', { description: `${(e as Error).message} Open it later and press Read now.` })
  }
}

/** One row of the form; with an id it is a link already saved. */
type NewLink = { id?: number; url: string; kind: LinkKind }
const EMPTY: NewLink = { url: '', kind: 'website' }

const badUrl = (url: string) => {
  const u = url.trim()
  return u !== '' && !/^(https?:\/\/)?[^\s/]+\.[^\s/]{2,}(\/\S*)?$/i.test(u)
}

export function LinkKindSelect({ value, onChange, disabled }: { value: LinkKind; onChange: (k: LinkKind) => void; disabled?: boolean }) {
  return (
    <Select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as LinkKind)} aria-label="Kind of link" className="!w-auto shrink-0">
      <option value="website">Social page or website</option>
      <option value="news">News page</option>
      <option value="feed">News feed (RSS)</option>
    </Select>
  )
}

/** As many links as the editor wants, saved together with the person or organization. */
function LinkRows({ rows, onChange, hint }: { rows: NewLink[]; onChange: (rows: NewLink[]) => void; hint: string }) {
  const put = (i: number, patch: Partial<NewLink>) => onChange(rows.map((r, n) => (n === i ? { ...r, ...patch } : r)))
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1.5 text-[0.8125rem] font-medium text-muted">Links</legend>
      {rows.map((r, i) => (
        <div key={i}>
          <div className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
            <Input value={r.url} onChange={(e) => put(i, { url: e.target.value })} placeholder="https://www.linkedin.com/company/name" aria-label={`Link ${i + 1}`} aria-invalid={badUrl(r.url)} maxLength={1000} />
            <LinkKindSelect value={r.kind} onChange={(kind) => put(i, { kind })} />
            <button type="button" aria-label={`Remove link ${i + 1}`} onClick={() => onChange(rows.length > 1 ? rows.filter((_, n) => n !== i) : [EMPTY])} className="rounded-lg p-1.5 text-faint hover:bg-danger/10 hover:text-danger">
              <X className="size-4" />
            </button>
          </div>
          {badUrl(r.url) && <p className="mt-1 text-xs text-danger">Paste the full address, for example https://x.com/name</p>}
        </div>
      ))}
      <Button type="button" size="sm" icon={<Plus className="size-3.5" />} onClick={() => onChange([...rows, EMPTY])}>Add another link</Button>
      <p className="text-xs text-faint">{hint}</p>
    </fieldset>
  )
}

const LINKS_HINT = 'LinkedIn, Facebook, X, Instagram, YouTube and other pages. Choose News page or News feed for pages whose stories should be read.'
const EDIT_HINT = "Change an address, remove it with ×, or add more. Nothing changes until you save, and a removed link won't come back with an update."

/** The links it has now, one row each, and an empty row for a new one. */
const rowsOf = (links: MedtechLink[] = []): NewLink[] => [
  ...links.map((l) => ({ id: l.id, url: l.url, kind: l.platform === 'news' || l.platform === 'feed' ? l.platform : ('website' as const) })),
  EMPTY,
]

/** Saves what changed in the rows. The person or organization is saved already, so a link that is refused is reported and the rest still go in. */
async function saveLinks(before: NewLink[], rows: NewLink[], owner: { person_id: number } | { org_id: number }) {
  const failed: string[] = []
  const attempt = async (url: string, run: () => Promise<unknown>) => {
    try {
      await run()
    } catch (e) {
      failed.push(`${url}: ${(e as Error).message}`)
    }
  }
  const kept = new Map(rows.filter((r) => r.id && r.url.trim()).map((r) => [r.id, r]))
  for (const old of before) {
    if (!old.id) continue
    const now = kept.get(old.id)
    if (!now) await attempt(old.url, () => medtechApi.setLink(old.id!, 'removed'))
    else if (now.url.trim() !== old.url || now.kind !== old.kind) await attempt(now.url, () => medtechApi.editLink(old.id!, { url: now.url.trim(), kind: now.kind }))
  }
  const seen = new Set<string>()
  for (const { id, url, kind } of rows) {
    const u = url.trim()
    if (id || !u || seen.has(u.toLowerCase())) continue
    seen.add(u.toLowerCase())
    await attempt(u, () => medtechApi.addLink({ url: u, kind, ...owner }))
  }
  if (failed.length) toast.error(failed.length === 1 ? "One link wasn't saved" : `${failed.length} links weren't saved`, { description: failed.join('\n') })
}

export function PersonForm({ person, data, onClose, onSaved }: { person?: MedtechPerson; data: MedtechOverview; onClose: () => void; onSaved: (id: number) => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(person ? [person.name, person.credentials].filter(Boolean).join(', ') : '')
  const [linkedin, setLinkedin] = useState('')
  const [role, setRole] = useState(person?.role ?? '')
  const [knownFor, setKnownFor] = useState(person?.known_for ?? '')
  const [section, setSection] = useState(person?.section ?? (data.sections.length ? '' : NEW))
  const [newSection, setNewSection] = useState('')
  const [org, setOrg] = useState(person?.org_id ? String(person.org_id) : '')
  const [newOrg, setNewOrg] = useState('')
  const [newSite, setNewSite] = useState('')
  const [photo, setPhoto] = useState<File | null>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [read, setRead] = useState(true)
  const [before] = useState(() => rowsOf(person?.links))
  const [links, setLinks] = useState(before)

  const save = useMutation({
    mutationFn: async () => {
      const up = photo ? await api.uploadImage(photo.name, await toBase64(await prepareImage(photo))) : null
      const body = {
        name, role, known_for: knownFor,
        section: section === NEW ? null : section, new_section: section === NEW ? newSection : null,
        org_id: org && org !== NEW ? Number(org) : null, new_org: org === NEW ? newOrg : null, new_org_website: org === NEW ? newSite : null,
        ...(up ? { photo_id: up.id } : {}),
      }
      return person ? medtechApi.editPerson(person.id, body) : medtechApi.addPerson({ ...body, linkedin })
    },
    onSuccess: async (p) => {
      toast.success(person ? 'Changes saved' : `${p.name} added`)
      await saveLinks(before, links, { person_id: p.id })
      if (!person && read) await readNow('people', p.id, qc)
      await qc.invalidateQueries({ queryKey: KEY })
      onSaved(p.id)
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const missing = !name.trim() ? 'Type the name' : !section ? 'Choose a section' : section === NEW && !newSection.trim() ? 'Name the new section' : org === NEW && !newOrg.trim() ? "Type the organization's name" : links.some((l) => badUrl(l.url)) ? 'Check the links marked in red' : undefined
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!missing) save.mutate()
  }
  return (
    <Modal open title={person ? `Edit ${person.name}` : 'Add a leader'} onClose={() => !save.isPending && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-5">
        <Field label="Name" hint="Add titles after a comma: Jane Doe, PhD"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} autoFocus /></Field>
        {!person && <Field label="LinkedIn profile" hint="Work history, education and biography come from here."><Input value={linkedin} onChange={(e) => setLinkedin(e.target.value)} placeholder="https://www.linkedin.com/in/name" /></Field>}
        <Field label="Role"><Input value={role} onChange={(e) => setRole(e.target.value)} maxLength={500} placeholder="Founder and CEO" /></Field>
        <Field label="Known for (optional)"><Textarea rows={2} value={knownFor} onChange={(e) => setKnownFor(e.target.value)} maxLength={1000} /></Field>
        <Field label="Section">
          <Select value={section} onChange={(e) => setSection(e.target.value)}>
            <option value="" disabled>Choose a section</option>
            {data.sections.map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}
            <option value={NEW}>New section…</option>
          </Select>
        </Field>
        {section === NEW && <Field label="New section's name"><Input value={newSection} onChange={(e) => setNewSection(e.target.value)} maxLength={120} /></Field>}
        <Field label="Organization">
          <Select value={org} onChange={(e) => setOrg(e.target.value)}>
            <option value="">None</option>
            <option value={NEW}>New organization…</option>
            {data.orgs.map((o) => <option key={o.id} value={o.id}>{o.name}{data.orgs.some((x) => x.id !== o.id && x.name === o.name) && o.website ? ` (${o.website.replace(/^https?:\/\/(www\.)?/, '')})` : ''}</option>)}
          </Select>
        </Field>
        {org === NEW && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Organization's name"><Input value={newOrg} onChange={(e) => setNewOrg(e.target.value)} maxLength={300} /></Field>
            <Field label="Its website"><Input value={newSite} onChange={(e) => setNewSite(e.target.value)} placeholder="https://company.com" /></Field>
          </div>
        )}
        <LinkRows rows={links} onChange={setLinks} hint={person ? EDIT_HINT : LINKS_HINT} />
        <div className="flex items-center gap-3">
          {(preview ?? person?.photo) && <SafeImg src={preview ?? person?.photo ?? undefined} alt="" className="size-14 rounded-full object-cover" />}
          <label className="inline-flex h-10 cursor-pointer items-center gap-2 rounded-lg border border-line bg-panel px-4 font-condensed text-[0.9375rem] font-semibold focus-within:border-accent hover:border-faint">
            <ImagePlus className="size-4" /> {preview || person?.photo ? 'Change photo' : 'Add photo (optional)'}
            <input
              type="file"
              accept="image/*"
              className="sr-only"
              onChange={async (e) => {
                const f = e.target.files?.[0]
                if (!f) return
                setPhoto(f)
                setPreview(await toBase64(f))
              }}
            />
          </label>
        </div>
        {!person && (
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} className="mt-0.5 size-4 accent-[var(--c-accent)]" />
            <span>Read their profile and find their pages now <span className="block text-xs text-faint">Takes about a minute. Uses about $0.004 of the Apify credit.</span></span>
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose} disabled={save.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending} disabled={Boolean(missing)} disabledReason={missing} tip={missing ? { title: person ? 'Save changes' : 'Add leader' } : undefined}>{person ? 'Save changes' : 'Add leader'}</Button>
        </div>
      </form>
    </Modal>
  )
}

export function OrgForm({ org, onClose, onSaved }: { org?: MedtechOrg; onClose: () => void; onSaved: (id: number) => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(org?.name ?? '')
  const [website, setWebsite] = useState(org?.website ?? '')
  const [description, setDescription] = useState(org?.description ?? '')
  const [read, setRead] = useState(true)
  const [before] = useState(() => rowsOf(org?.links))
  const [links, setLinks] = useState(before)
  const save = useMutation({
    mutationFn: () => {
      // Only what changed: a description left alone keeps following the website.
      const body = { name, ...(website !== (org?.website ?? '') ? { website } : {}), ...(description !== (org?.description ?? '') ? { description } : {}) }
      return org ? medtechApi.editOrg(org.id, body) : medtechApi.addOrg(body)
    },
    onSuccess: async ({ id }) => {
      toast.success(org ? 'Changes saved' : `${name.trim()} added`)
      await saveLinks(before, links, { org_id: id })
      if (read && website.trim() && website !== (org?.website ?? '')) await readNow('orgs', id, qc)
      await qc.invalidateQueries({ queryKey: KEY })
      onSaved(id)
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const missing = !name.trim() ? 'Type the name' : links.some((l) => badUrl(l.url)) ? 'Check the links marked in red' : undefined
  return (
    <Modal open title={org ? `Edit ${org.name}` : 'Add an organization'} onClose={() => !save.isPending && onClose()}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!missing) save.mutate()
        }}
        className="space-y-4 p-5"
      >
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} autoFocus /></Field>
        <Field label="Website" hint="Its social pages and news page are found from here."><Input value={website} onChange={(e) => setWebsite(e.target.value)} placeholder="https://company.com" /></Field>
        <LinkRows rows={links} onChange={setLinks} hint={org ? EDIT_HINT : LINKS_HINT} />
        <Field label="Description (optional)" hint="Left empty, the website's own description is used."><Textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} /></Field>
        {website.trim() && website !== (org?.website ?? '') && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} className="size-4 accent-[var(--c-accent)]" /> Find its social pages and news page now
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose} disabled={save.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending} disabled={Boolean(missing)} disabledReason={missing} tip={missing ? { title: org ? 'Save changes' : 'Add organization' } : undefined}>{org ? 'Save changes' : 'Add organization'}</Button>
        </div>
      </form>
    </Modal>
  )
}
