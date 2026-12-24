import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { ArrowUpRight, Building2, Check, CircleAlert, Globe, HeartPulse, LoaderCircle, MapPin, Newspaper, Pencil, Plus, RefreshCw, Rss, Search, Trash2, UserRound } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Card, Empty, Input, PageHeader, SafeImg, Select, Skeleton } from '../components/ui'
import { useConfirm } from '../lib/confirm'
import { ago, host, plural } from '../lib/format'
import { FOUND_ON, PLATFORM_NAME, medtechApi } from '../lib/medtech'
import type { LinkPlatform, MedtechLink, MedtechOrg, MedtechOverview, MedtechPerson, MedtechStatus } from '../lib/medtech'
import { OrgForm, PersonForm } from './MedtechForms'
import { Modal } from './workspace/shared'

const KEY = ['medtech']
const MARK: Partial<Record<LinkPlatform, { text: string; bg: string }>> = {
  linkedin: { text: 'in', bg: 'bg-[#0A66C2]' },
  x: { text: 'X', bg: 'bg-black' },
  facebook: { text: 'f', bg: 'bg-[#1877F2]' },
  instagram: { text: 'IG', bg: 'bg-[#C13584]' },
  youtube: { text: 'YT', bg: 'bg-[#CC0000]' },
  tiktok: { text: 'TT', bg: 'bg-black' },
  threads: { text: '@', bg: 'bg-black' },
  bluesky: { text: 'BS', bg: 'bg-[#0A6CD6]' },
  vimeo: { text: 'V', bg: 'bg-[#11799B]' },
  medium: { text: 'M', bg: 'bg-black' },
  flickr: { text: 'fl', bg: 'bg-[#C4006E]' },
  github: { text: 'GH', bg: 'bg-[#24292F]' },
}

function Mark({ platform }: { platform: LinkPlatform }) {
  const m = MARK[platform]
  const Icon = platform === 'news' ? Newspaper : platform === 'feed' ? Rss : platform === 'bio' ? UserRound : Globe
  return (
    <span aria-hidden className={clsx('grid size-6 shrink-0 place-items-center rounded-md font-sans text-[0.6875rem] font-bold leading-none text-white', m?.bg ?? 'bg-emerald-700')}>
      {m ? m.text : <Icon className="size-3.5" />}
    </span>
  )
}

/** One row of small icons; a dot marks links an editor still has to check. */
function LinkIcons({ links }: { links: MedtechLink[] }) {
  if (!links.length) return <span className="text-xs text-faint">None found</span>
  return (
    <div className="flex flex-wrap gap-1.5">
      {links.map((l) => (
        <Tip
          key={l.id}
          tip={{ title: PLATFORM_NAME[l.platform], description: `${l.url.replace(/^https?:\/\/(www\.)?/, '')}. ${l.status === 'check' ? 'Found by name: check it is the right one.' : `${FOUND_ON[l.found_on]}.`}` }}
        >
          <a
            href={l.url}
            target="_blank"
            rel="noreferrer"
            aria-label={`${PLATFORM_NAME[l.platform]}${l.status === 'check' ? ' (to check)' : ''}`}
            onClick={(e) => e.stopPropagation()}
            className="relative rounded-md transition-transform hover:scale-110"
          >
            <Mark platform={l.platform} />
            {l.status === 'check' && <span className="absolute -right-1 -top-1 size-2.5 rounded-full border-2 border-panel bg-accent" />}
          </a>
        </Tip>
      ))}
    </div>
  )
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      {children}
    </section>
  )
}

/** The links of one person or organization: open, confirm, remove, add. */
function LinkEditor({ links, owner, name }: { links: MedtechLink[]; owner: { person_id: number } | { org_id: number }; name: string }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [url, setUrl] = useState('')
  const refresh = () => qc.invalidateQueries({ queryKey: KEY })
  const change = useMutation({
    mutationFn: ({ id, status }: { id: number; status: MedtechLink['status'] }) => medtechApi.setLink(id, status),
    onSuccess: (l) => {
      toast.success(l.status === 'removed' ? 'Link removed' : 'Link confirmed', { description: PLATFORM_NAME[l.platform] })
      refresh()
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const add = useMutation({
    mutationFn: () => medtechApi.addLink({ url, ...owner }),
    onSuccess: (l) => {
      toast.success(`${PLATFORM_NAME[l.platform]} link added`)
      setUrl('')
      refresh()
    },
    onError: (e: Error) => toast.error("The link wasn't added", { description: e.message }),
  })
  const remove = async (l: MedtechLink) => {
    const ok = await confirm({ title: `Remove this ${PLATFORM_NAME[l.platform]} link?`, body: `${l.url} is removed from ${name} and won't be added again by an update.`, confirmLabel: 'Remove link', tone: 'danger' })
    if (ok) change.mutate({ id: l.id, status: 'removed' })
  }
  return (
    <div className="space-y-2">
      <ul className="divide-y divide-line-soft rounded-xl border border-line-soft">
        {links.length === 0 && <li className="px-3 py-2.5 text-sm text-faint">No links yet.</li>}
        {links.map((l) => (
          <li key={l.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5">
            <Mark platform={l.platform} />
            <div className="min-w-0 flex-1">
              <a href={l.url} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 text-sm font-medium hover:text-accent hover:underline">
                <span className="truncate">{l.url.replace(/^https?:\/\/(www\.)?/, '')}</span> <ArrowUpRight className="size-3.5 shrink-0" />
              </a>
              <p className="text-xs text-faint">{PLATFORM_NAME[l.platform]} · {FOUND_ON[l.found_on]}</p>
              {l.status === 'check' && l.evidence && <p className="mt-1 line-clamp-2 text-xs text-muted">{l.evidence}</p>}
            </div>
            {l.status === 'check' && (
              <Button size="sm" icon={<Check className="size-3.5" />} disabled={change.isPending} onClick={() => change.mutate({ id: l.id, status: 'ok' })} tip={{ title: 'This is the right one', description: `Open it first. Keep it only if it really belongs to ${name}.` }}>
                Confirm
              </Button>
            )}
            <Tip tip={{ title: 'Remove link', description: "It won't come back with the next update." }}>
              <button type="button" aria-label={`Remove ${PLATFORM_NAME[l.platform]} link`} disabled={change.isPending} onClick={() => remove(l)} className="rounded-lg p-1.5 text-faint hover:bg-danger/10 hover:text-danger disabled:opacity-50">
                <Trash2 className="size-4" />
              </button>
            </Tip>
          </li>
        ))}
      </ul>
      <form
        className="flex gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          if (url.trim()) add.mutate()
        }}
      >
        <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Paste a social page or website address" aria-label="New link address" />
        <Button type="submit" icon={<Plus className="size-4" />} loading={add.isPending} disabled={!url.trim()}>Add link</Button>
      </form>
    </div>
  )
}

/** Read again, Edit and Remove, for a person or an organization. */
function RowActions({ kind, id, name, busy, removeNote, onEdit, onRemoved }: { kind: 'people' | 'orgs'; id: number; name: string; busy: boolean; removeNote: string; onEdit: () => void; onRemoved: () => void }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const read = useMutation({
    mutationFn: () => medtechApi.read(kind, id),
    onSuccess: (s) => {
      qc.setQueryData([...KEY, 'status'], s)
      toast.success(`Reading ${name} now`, { description: 'About a minute. This window fills in by itself.' })
    },
    onError: (e: Error) => toast.error("That didn't start", { description: e.message }),
  })
  const remove = useMutation({
    mutationFn: () => medtechApi.remove(kind, id),
    onSuccess: () => {
      toast.success(`${name} removed`)
      onRemoved()
      qc.invalidateQueries({ queryKey: KEY })
    },
    onError: (e: Error) => toast.error(`${name} wasn't removed`, { description: e.message }),
  })
  return (
    <div className="flex flex-wrap gap-2">
      <Button size="sm" icon={<Pencil className="size-3.5" />} onClick={onEdit}>Edit</Button>
      <Button
        size="sm"
        icon={<RefreshCw className="size-3.5" />}
        loading={read.isPending}
        disabled={busy}
        disabledReason="An update is running. Wait until it is done."
        onClick={() => read.mutate()}
        tip={{ title: 'Read now', description: kind === 'people' ? 'Reads the LinkedIn profile again and looks for other pages. Uses about $0.004 of the Apify credit.' : 'Reads the website again for social pages and the news page.' }}
      >
        Read now
      </Button>
      <Button
        size="sm"
        variant="ghost"
        icon={<Trash2 className="size-3.5" />}
        loading={remove.isPending}
        onClick={async () => {
          if (await confirm({ title: `Remove ${name}?`, body: removeNote, confirmLabel: 'Remove', tone: 'danger' })) remove.mutate()
        }}
      >
        Remove
      </Button>
    </div>
  )
}

function OtherSite({ org }: { org: MedtechOrg }) {
  return (
    <p className="flex items-start gap-2 rounded-lg bg-accent/10 p-3 text-sm">
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-accent" />
      <span>The Who's Who links {org.name} to a website named “{org.site_name ?? host(org.website ?? '')}”. The pages found there may belong to that organization, not to {org.name}.</span>
    </p>
  )
}

function PersonDialog({ person, org, section, busy, onClose, onOrg, onEdit }: { person: MedtechPerson; org?: MedtechOrg; section?: string; busy: boolean; onClose: () => void; onOrg: (id: number) => void; onEdit: () => void }) {
  const detail = useQuery({ queryKey: [...KEY, 'person', person.id], queryFn: () => medtechApi.person(person.id) })
  const d = detail.data
  const p = d?.profile
  const awards = [...(p?.honors ?? []), ...(p?.certifications ?? [])]
  const works = [...(p?.publications ?? []), ...(p?.patents ?? []).map((x) => ({ ...x, issuedBy: x.number ? `Patent ${x.number}` : 'Patent' }))]
  return (
    <Modal open wide title={[person.name, person.credentials].filter(Boolean).join(', ')} onClose={onClose}>
      <div className="space-y-6 p-5">
        <div className="flex items-start gap-4">
          <SafeImg src={person.photo ?? undefined} alt="" className="size-20 shrink-0 rounded-2xl object-cover" />
          <div className="min-w-0 space-y-1">
            <p className="font-medium">{person.role}</p>
            {person.known_for && <p className="text-sm text-muted">{person.known_for}</p>}
            {org && <button type="button" onClick={() => onOrg(org.id)} className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline"><Building2 className="size-4" /> {org.name}</button>}
            <p className="text-xs text-faint">{[section, person.location, person.followers ? `${person.followers.toLocaleString()} LinkedIn followers` : null].filter(Boolean).join(' · ')}</p>
          </div>
        </div>
        <RowActions kind="people" id={person.id} name={person.name} busy={busy} onEdit={onEdit} onRemoved={onClose} removeNote="They leave this list, and an update won't bring them back. You can add them again later by name." />
        <Block title="Links"><LinkEditor links={person.links} owner={{ person_id: person.id }} name={person.name} /></Block>
        {detail.isLoading && <Skeleton className="h-40" />}
        {detail.isError && <p className="text-sm text-danger">The profile couldn't load: {(detail.error as Error).message}</p>}
        {d && !p && <p className="rounded-lg bg-panel-2 p-3 text-sm text-muted">{person.profile_error ?? (person.links.some((l) => l.platform === 'linkedin') ? 'The LinkedIn profile has not been read yet. Press Read now.' : "The Who's Who gives no LinkedIn profile for this person. Add it under Links, then press Read now.")}</p>}
        {(d?.headline || d?.about) && (
          <Block title="About">
            {d.headline && <p className="text-sm font-medium">{d.headline}</p>}
            {d.about && <p className="mt-1 whitespace-pre-line text-sm text-muted">{d.about}</p>}
          </Block>
        )}
        {p && p.experience.length > 0 && (
          <Block title="Work history">
            <ul className="space-y-2.5">
              {p.experience.map((j, i) => (
                <li key={i} className="text-sm">
                  <span className="font-medium">{j.title}</span>
                  {j.company && <> · {j.company_linkedin ? <a href={j.company_linkedin} target="_blank" rel="noreferrer" className="text-accent hover:underline">{j.company}</a> : j.company}</>}
                  <span className="block text-xs text-faint">{[[j.start, j.end].filter(Boolean).join(' – '), j.location].filter(Boolean).join(' · ')}</span>
                </li>
              ))}
            </ul>
          </Block>
        )}
        {p && p.education.length > 0 && (
          <Block title="Education">
            <ul className="space-y-1.5 text-sm">
              {p.education.map((e, i) => <li key={i}><span className="font-medium">{e.school}</span> <span className="text-muted">{[e.degree, e.field].filter(Boolean).join(', ')}</span> <span className="text-xs text-faint">{e.period}</span></li>)}
            </ul>
          </Block>
        )}
        {awards.length > 0 && <Block title="Awards and certifications"><ul className="space-y-1 text-sm">{awards.map((x, i) => <li key={i}>{x.title} <span className="text-xs text-faint">{[x.issuedBy, x.issuedAt].filter(Boolean).join(', ')}</span></li>)}</ul></Block>}
        {works.length > 0 && <Block title="Publications and patents"><ul className="space-y-1 text-sm">{works.map((x, i) => <li key={i}>{x.title} <span className="text-xs text-faint">{[x.issuedBy, x.issuedAt ?? x.publishedAt].filter(Boolean).join(', ')}</span></li>)}</ul></Block>}
        {p && p.skills.length > 0 && <Block title="Skills"><p className="text-sm text-muted">{p.skills.join(', ')}</p></Block>}
        {person.profile_read_at && <p className="text-xs text-faint">LinkedIn profile read {ago(person.profile_read_at)}.</p>}
      </div>
    </Modal>
  )
}

function OrgDialog({ org, people, busy, onClose, onPerson, onEdit }: { org: MedtechOrg; people: MedtechPerson[]; busy: boolean; onClose: () => void; onPerson: (id: number) => void; onEdit: () => void }) {
  return (
    <Modal open wide title={org.name} onClose={onClose}>
      <div className="space-y-6 p-5">
        {org.website && <a href={org.website} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline"><Globe className="size-4" /> {host(org.website)}</a>}
        <RowActions kind="orgs" id={org.id} name={org.name} busy={busy} onEdit={onEdit} onRemoved={onClose} removeNote="It leaves this list, and an update won't bring it back. Its people have to be moved or removed first." />
        {org.site_is_other && <OtherSite org={org} />}
        {org.site_error && !org.site_read_at && <p className="rounded-lg bg-panel-2 p-3 text-sm text-muted">The website couldn't be read: {org.site_error} Press Read now to try again.</p>}
        {org.description && <Block title="What its website says"><p className="text-sm text-muted">{org.description}</p></Block>}
        <Block title="Links"><LinkEditor links={org.links} owner={{ org_id: org.id }} name={org.name} /></Block>
        {people.length > 0 && <Block title="People">
          <ul className="space-y-2">
            {people.map((p) => (
              <li key={p.id}>
                <button type="button" onClick={() => onPerson(p.id)} className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-panel-2">
                  <SafeImg src={p.photo ?? undefined} alt="" className="size-9 rounded-full object-cover" />
                  <span className="min-w-0"><span className="block text-sm font-medium">{p.name}</span><span className="block truncate text-xs text-faint">{p.role}</span></span>
                </button>
              </li>
            ))}
          </ul>
        </Block>}
      </div>
    </Modal>
  )
}

function Progress({ status }: { status: MedtechStatus }) {
  if (status.running)
    return (
      <Card className="mb-6 p-4">
        <div role="status" className="flex items-center gap-3 text-sm">
          <LoaderCircle className="size-4 animate-spin text-accent" />
          <span className="min-w-0 flex-1 truncate">{status.step}</span>
          {!!status.total && <span className="font-mono text-xs text-faint">{status.done}/{status.total}</span>}
        </div>
        {!!status.total && <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full bg-accent transition-all" style={{ width: `${(100 * (status.done ?? 0)) / status.total}%` }} /></div>}
        <p className="mt-2 text-xs text-faint">You can leave this page; the update carries on.</p>
      </Card>
    )
  const problems = [status.error, ...(status.errors ?? [])].filter(Boolean) as string[]
  if (!problems.length) return null
  return (
    <div className="mb-6 flex items-start gap-3 rounded-xl border border-danger/30 bg-danger/5 p-4 text-sm">
      <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" />
      <div>{problems.map((e) => <p key={e}>{e}</p>)}</div>
    </div>
  )
}

const TH = 'px-4 py-3 text-left text-xs font-medium text-faint'

export function MarylandMedTech() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const [tab, setTab] = useState<'people' | 'orgs'>('people')
  const [params, setParams] = useSearchParams()
  const section = params.get('section') ?? '' // in the address, so the dashboard can open one section
  const setSection = (key: string) => setParams(key ? { section: key } : {}, { replace: true })
  const [platform, setPlatform] = useState('')
  const [search, setSearch] = useState('')
  const [open, setOpen] = useState<{ kind: 'person' | 'org'; id: number } | null>(null)
  const [form, setForm] = useState<{ kind: 'person' | 'org'; id?: number } | null>(null)

  const data = useQuery({ queryKey: KEY, queryFn: medtechApi.overview })
  const status = useQuery({ queryKey: [...KEY, 'status'], queryFn: medtechApi.status, refetchInterval: (q) => (q.state.data?.running ? 2500 : false) })
  const st = status.data ?? data.data?.status
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && st && !st.running) {
      const r = st.result
      if (r) toast.success('Update finished', { description: `${plural(r.new_people ?? 0, 'new person', 'new people')}, ${plural(r.profiles ?? 0, 'profile')} read, ${plural((r.org_links ?? 0) + (r.people_links ?? 0), 'new link')}.` })
      qc.invalidateQueries({ queryKey: KEY })
    }
    wasRunning.current = Boolean(st?.running)
  }, [st, qc])

  const collect = useMutation({
    mutationFn: medtechApi.collect,
    onSuccess: (s) => qc.setQueryData([...KEY, 'status'], s),
    onError: (e: Error) => toast.error("The update didn't start", { description: e.message }),
  })
  const update = async () => {
    const w = st?.waiting
    const first = !data.data?.people.length
    const ok = await confirm({
      title: first ? "Get the Who's Who people?" : "Check the Who's Who for changes?",
      body: first
        ? "This reads the whole Who's Who, every LinkedIn profile, every organization's website and a web search for each person. It takes about 15 minutes and uses about $0.35 of the Apify credit."
        : `This adds new people and organizations and fills in what is missing${w ? ` (${plural(w.profiles, 'profile')}, ${plural(w.sites, 'website')}, ${plural(w.accounts, 'web search', 'web searches')} waiting)` : ''}. Each LinkedIn profile not read yet costs $0.004 of the Apify credit; the ones already read are not paid for again.`,
      confirmLabel: first ? 'Get people' : 'Update',
    })
    if (ok) collect.mutate()
  }

  const d: MedtechOverview | undefined = data.data
  const orgById = useMemo(() => new Map((d?.orgs ?? []).map((o) => [o.id, o])), [d])
  const sectionTitle = useMemo(() => new Map((d?.sections ?? []).map((s) => [s.key, s.title])), [d])
  const q = search.trim().toLowerCase()
  const hasLink = (links: MedtechLink[]) => !platform || (platform === 'check' ? links.some((l) => l.status === 'check') : links.some((l) => l.platform === platform))
  const people = (d?.people ?? []).filter((p) => {
    const words = [p.name, p.credentials, p.role, p.known_for, p.headline, p.location, orgById.get(p.org_id ?? -1)?.name, ...p.current.map((j) => j.company)].join(' ').toLowerCase()
    return (!section || p.section === section) && words.includes(q) && hasLink(p.links)
  })
  const inSection = new Set((d?.people ?? []).filter((p) => p.section === section).map((p) => p.org_id))
  const orgs = (d?.orgs ?? []).filter((o) => (!section || inSection.has(o.id)) && [o.name, o.site_name, o.description, o.website].join(' ').toLowerCase().includes(q) && hasLink(o.links))
  const shown = tab === 'people' ? people.length : orgs.length
  const platforms = [...new Set([...(d?.people ?? []), ...(d?.orgs ?? [])].flatMap((x) => x.links.map((l) => l.platform)))]
  const toCheck = [...(d?.people ?? []), ...(d?.orgs ?? [])].flatMap((x) => x.links).filter((l) => l.status === 'check').length

  const person = open?.kind === 'person' ? d?.people.find((p) => p.id === open.id) : undefined
  const org = open?.kind === 'org' ? orgById.get(open.id) : undefined
  const clear = () => {
    setSection('')
    setPlatform('')
    setSearch('')
  }

  return (
    <div>
      <PageHeader
        eyebrow="Intelligence · who's who"
        title="Maryland MedTech"
        actions={
          <>
          <Button icon={<Plus className="size-4" />} disabled={!d} onClick={() => setForm({ kind: tab === 'people' ? 'person' : 'org' })}>{tab === 'people' ? 'Add person' : 'Add organization'}</Button>
          <Button variant="primary" icon={<RefreshCw className="size-4" />} loading={st?.running || collect.isPending} disabled={!d} onClick={update} tip={{ title: 'Update the list', description: "Read the Who's Who again, add new people and fill in missing profiles and links. What you added or changed stays." }}>
            {st?.running ? 'Updating' : d?.people.length ? 'Update' : 'Get people'}
          </Button>
          </>
        }
      >
        The people building and funding Maryland medtech, their organizations and all their public pages, from{' '}
        <a href={d?.source_url ?? 'https://ecphoracapital.com/whos-who/'} target="_blank" rel="noreferrer" className="text-accent hover:underline">Ecphora Capital's Who's Who</a>. Their news is on{' '}
        <Link to="/medtech-news" className="text-accent hover:underline">MedTech News Review</Link>.
      </PageHeader>

      {st && <Progress status={st} />}

      {data.isLoading ? (
        <div className="space-y-3">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-16" />)}</div>
      ) : data.isError ? (
        <Empty icon={<HeartPulse className="size-6" />} title="The list couldn't load" action={<Button onClick={() => data.refetch()}>Try again</Button>}>{(data.error as Error).message}</Empty>
      ) : !d?.people.length && !d?.orgs.length ? (
        <Empty icon={<HeartPulse className="size-6" />} title="No people yet" action={!st?.running && <Button variant="primary" onClick={update}>Get people</Button>}>
          {st?.running ? 'People appear here as soon as the first step is done.' : "Get the Who's Who people with their LinkedIn profiles, organizations and social pages."}
        </Empty>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <div className="flex rounded-xl border border-line bg-panel p-1" role="tablist">
              {([['people', 'People', d.people.length], ['orgs', 'Organizations', d.orgs.length]] as const).map(([key, label, n]) => (
                <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)} className={clsx('rounded-lg px-3 py-1.5 text-sm transition-colors', tab === key ? 'bg-accent text-on-accent' : 'text-muted hover:text-ink')}>
                  {label} <span className="font-mono text-xs opacity-75">{n}</span>
                </button>
              ))}
            </div>
            <div className="relative min-w-[200px] flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-faint" />
              <Input type="search" placeholder={tab === 'people' ? 'Search by name, role, company or city' : 'Search organizations'} aria-label="Search" value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
            </div>
            <Select value={section} onChange={(e) => setSection(e.target.value)} className="!w-auto max-w-full" aria-label="Section">
              <option value="">All sections</option>
              {d.sections.map((s) => <option key={s.key} value={s.key}>{s.title}</option>)}
            </Select>
            <Select value={platform} onChange={(e) => setPlatform(e.target.value)} className="!w-auto" aria-label="Links">
              <option value="">Any links</option>
              <option value="check">Links to check ({toCheck})</option>
              {platforms.map((p) => <option key={p} value={p}>Has {PLATFORM_NAME[p]}</option>)}
            </Select>
          </div>

          {shown === 0 ? (
            <Empty icon={<Search className="size-6" />} title="Nothing matches" action={<Button onClick={clear}>Clear search and filters</Button>} />
          ) : (
            <Card className="overflow-x-auto">
              {tab === 'people' ? (
                <table className="w-full min-w-[60rem] text-sm">
                  <thead className="border-b border-line-soft"><tr><th className={TH}>Person</th><th className={TH}>Role</th><th className={TH}>Organization</th><th className={TH}>Works at now (LinkedIn)</th><th className={TH}>Links</th></tr></thead>
                  <tbody className="divide-y divide-line-soft">
                    {people.map((p) => {
                      const o = orgById.get(p.org_id ?? -1)
                      return (
                        <tr key={p.id} onClick={() => setOpen({ kind: 'person', id: p.id })} className="cursor-pointer align-top hover:bg-panel-2/50">
                          <td className="px-4 py-3">
                            <div className="flex items-center gap-3">
                              <SafeImg src={p.photo ?? undefined} alt="" className="size-11 shrink-0 rounded-full object-cover" />
                              <div>
                                <button type="button" className="text-left font-semibold hover:text-accent">{p.name}{p.credentials && <span className="font-normal text-faint">, {p.credentials}</span>}</button>
                                {p.location && <p className="flex items-center gap-1 text-xs text-faint"><MapPin className="size-3 shrink-0" /> {p.location.replace(', United States', '')}</p>}
                                {!p.listed && <p className="text-xs text-accent">No longer in the Who's Who</p>}
                                {p.added_by === 'editor' && <p className="text-xs text-faint">Added by an editor</p>}
                              </div>
                            </div>
                          </td>
                          <td className="max-w-xs px-4 py-3"><p>{p.role}</p><p className="text-xs text-faint">{sectionTitle.get(p.section)}</p></td>
                          <td className="max-w-[14rem] px-4 py-3">{o ? <button type="button" onClick={(e) => { e.stopPropagation(); setOpen({ kind: 'org', id: o.id }) }} className="text-left font-medium text-accent hover:underline">{o.name}</button> : <span className="text-faint">Not given</span>}</td>
                          <td className="max-w-[16rem] px-4 py-3 text-muted">
                            {p.current.slice(0, 2).map((j, i) => <p key={i} className="truncate" title={`${j.title ?? ''} at ${j.company ?? ''}`}>{j.company ?? j.title}</p>)}
                            {p.current.length > 2 && <p className="text-xs text-faint">+{p.current.length - 2} more</p>}
                            {!p.current.length && <span className="text-faint">{p.profile_read_at ? 'Not given' : 'Not read'}</span>}
                          </td>
                          <td className="px-4 py-3"><LinkIcons links={p.links} /></td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              ) : (
                <table className="w-full min-w-[52rem] text-sm">
                  <thead className="border-b border-line-soft"><tr><th className={TH}>Organization</th><th className={TH}>Website</th><th className={TH}>People</th><th className={TH}>Links</th></tr></thead>
                  <tbody className="divide-y divide-line-soft">
                    {orgs.map((o) => (
                      <tr key={o.id} onClick={() => setOpen({ kind: 'org', id: o.id })} className="cursor-pointer align-top hover:bg-panel-2/50">
                        <td className="max-w-sm px-4 py-3"><button type="button" className="text-left font-semibold hover:text-accent">{o.name}</button>{o.description && <p className="line-clamp-2 text-xs text-faint">{o.description}</p>}</td>
                        <td className="px-4 py-3">
                          {o.website && <a href={o.website} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} className="text-accent hover:underline">{host(o.website)}</a>}
                          {o.site_is_other && <Tip tip={{ title: "Another organization's website", description: `It calls itself “${o.site_name}”. Its pages may not be ${o.name}'s own.` }}><p className="w-fit cursor-help text-xs text-muted underline decoration-dotted">Another name on this site</p></Tip>}
                        </td>
                        <td className="px-4 py-3 text-muted">{d.people.filter((p) => p.org_id === o.id).map((p) => p.name).join(', ')}</td>
                        <td className="px-4 py-3"><LinkIcons links={o.links} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Card>
          )}
          <p className="mt-3 text-xs text-faint">
            {plural(shown, tab === 'people' ? 'person' : 'organization', tab === 'people' ? 'people' : 'organizations')} shown{st?.finished_at ? ` · updated ${ago(st.finished_at)}` : ''}. An orange dot marks a link found by name that an editor should check.
          </p>
        </>
      )}

      {d && form?.kind === 'person' && (
        <PersonForm
          person={d.people.find((p) => p.id === form.id)}
          data={d}
          onClose={() => setForm(null)}
          onSaved={(id) => {
            setForm(null)
            setOpen({ kind: 'person', id })
          }}
        />
      )}
      {d && form?.kind === 'org' && (
        <OrgForm
          org={form.id ? orgById.get(form.id) : undefined}
          onClose={() => setForm(null)}
          onSaved={(id) => {
            setForm(null)
            setOpen({ kind: 'org', id })
          }}
        />
      )}
      {person && !form && <PersonDialog key={person.id} busy={Boolean(st?.running)} onEdit={() => setForm({ kind: 'person', id: person.id })} person={person} org={orgById.get(person.org_id ?? -1)} section={sectionTitle.get(person.section)} onClose={() => setOpen(null)} onOrg={(id) => setOpen({ kind: 'org', id })} />}
      {org && !form && <OrgDialog key={org.id} busy={Boolean(st?.running)} onEdit={() => setForm({ kind: 'org', id: org.id })} org={org} people={d?.people.filter((p) => p.org_id === org.id) ?? []} onClose={() => setOpen(null)} onPerson={(id) => setOpen({ kind: 'person', id })} />}
    </div>
  )
}
