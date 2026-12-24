/** Maryland MedTech: the forms to add or edit a person or an organization. */
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ImagePlus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'
import { Button, Field, Input, SafeImg, Select, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { prepareImage, toBase64 } from '../lib/files'
import { medtechApi } from '../lib/medtech'
import type { MedtechOrg, MedtechOverview, MedtechPerson } from '../lib/medtech'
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
      if (!person && read) await readNow('people', p.id, qc)
      await qc.invalidateQueries({ queryKey: KEY })
      onSaved(p.id)
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const missing = !name.trim() ? 'Type the name' : !section ? 'Choose a section' : section === NEW && !newSection.trim() ? 'Name the new section' : org === NEW && !newOrg.trim() ? "Type the organization's name" : undefined
  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!missing) save.mutate()
  }
  return (
    <Modal open title={person ? `Edit ${person.name}` : 'Add a person'} onClose={() => !save.isPending && onClose()}>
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
        <div className="flex items-center gap-3">
          {(preview ?? person?.photo) && <SafeImg src={preview ?? person?.photo ?? undefined} alt="" className="size-14 rounded-full object-cover" />}
          <label className="inline-flex h-10 cursor-pointer items-center gap-2 rounded-lg border border-line bg-panel px-4 text-sm font-medium focus-within:border-accent hover:border-faint">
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
          <Button type="submit" variant="primary" loading={save.isPending} disabled={Boolean(missing)} disabledReason={missing} tip={missing ? { title: person ? 'Save changes' : 'Add person' } : undefined}>{person ? 'Save changes' : 'Add person'}</Button>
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
  const save = useMutation({
    mutationFn: () => {
      // Only what changed: a description left alone keeps following the website.
      const body = { name, ...(website !== (org?.website ?? '') ? { website } : {}), ...(description !== (org?.description ?? '') ? { description } : {}) }
      return org ? medtechApi.editOrg(org.id, body) : medtechApi.addOrg(body)
    },
    onSuccess: async ({ id }) => {
      toast.success(org ? 'Changes saved' : `${name.trim()} added`)
      if (read && website.trim() && website !== (org?.website ?? '')) await readNow('orgs', id, qc)
      await qc.invalidateQueries({ queryKey: KEY })
      onSaved(id)
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  return (
    <Modal open title={org ? `Edit ${org.name}` : 'Add an organization'} onClose={() => !save.isPending && onClose()}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (name.trim()) save.mutate()
        }}
        className="space-y-4 p-5"
      >
        <Field label="Name"><Input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} autoFocus /></Field>
        <Field label="Website" hint="Its social pages and news page are found from here."><Input value={website} onChange={(e) => setWebsite(e.target.value)} placeholder="https://company.com" /></Field>
        <Field label="Description (optional)" hint="Left empty, the website's own description is used."><Textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={2000} /></Field>
        {website.trim() && website !== (org?.website ?? '') && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} className="size-4 accent-[var(--c-accent)]" /> Find its social pages and news page now
          </label>
        )}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose} disabled={save.isPending}>Cancel</Button>
          <Button type="submit" variant="primary" loading={save.isPending} disabled={!name.trim()}>{org ? 'Save changes' : 'Add organization'}</Button>
        </div>
      </form>
    </Modal>
  )
}
