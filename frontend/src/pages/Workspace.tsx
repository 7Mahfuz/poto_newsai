import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Archive, ArchiveRestore, ArrowLeft, FileAudio, FileSignature, Inbox, MessagesSquare, PencilLine, Plus, Search, Sparkles, Trash2, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Empty, Eyebrow, Input, Skeleton } from '../components/ui'
import { useConfirm } from '../lib/confirm'
import { ago } from '../lib/format'
import * as queue from '../lib/mediaQueue'
import { ws as api } from '../lib/workspace'
import type { Workspace as WorkspaceT } from '../lib/workspace'
import { WorkspaceChat } from './workspace/WorkspaceChat'
import { WorkspaceInbox } from './workspace/WorkspaceInbox'
import { WorkspaceMaterials } from './workspace/WorkspaceMaterials'

export function Workspace() {
  const { id } = useParams()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const inInbox = id === 'inbox'
  const wsId = id && !inInbox ? Number(id) : null

  // Long uploads keep going on other pages; when a part lands, refresh that workspace.
  useEffect(() => {
    queue.setOnItemChange((changed) => {
      qc.invalidateQueries({ queryKey: ['workspace', changed] })
      qc.invalidateQueries({ queryKey: ['workspaces'] })
    })
    return () => queue.setOnItemChange(null)
  }, [qc])

  const create = useMutation({
    mutationFn: () => api.create({}),
    onSuccess: (w) => {
      qc.invalidateQueries({ queryKey: ['workspaces'] })
      qc.setQueryData(['workspace', w.id], w)
      navigate(`/workspace/${w.id}`)
    },
    onError: (e: Error) => toast.error("The workspace wasn't made", { description: e.message }),
  })

  return (
    <div className="grid gap-4 lg:grid-cols-[250px_minmax(0,1fr)]">
      <aside className={clsx('space-y-3', (wsId || inInbox) && 'hidden lg:block')}>
        <div className="lg:hidden">
          <Eyebrow>Editorial workspace</Eyebrow>
          <h1 className="display mt-1 text-3xl font-bold">Workspace</h1>
        </div>
        <Button variant="primary" className="w-full" icon={<Plus className="size-4" />} loading={create.isPending} onClick={() => create.mutate()} tip={{ title: 'New workspace', description: 'One conversation per event, interview or project, with its own files, recordings and drafts.' }}>
          New workspace
        </Button>
        <ConversationList activeId={wsId} inInbox={inInbox} />
      </aside>
      <section className={clsx('min-w-0', !wsId && !inInbox && 'hidden lg:block')}>
        {inInbox ? (
          <>
            <BackLink />
            <WorkspaceInbox />
          </>
        ) : wsId ? (
          <WorkspaceView key={wsId} id={wsId} />
        ) : (
          <Welcome onNew={() => create.mutate()} busy={create.isPending} />
        )}
      </section>
    </div>
  )
}

function BackLink() {
  return (
    <Link to="/workspace" className="mb-3 inline-flex items-center gap-1 text-sm text-muted hover:text-ink lg:hidden">
      <ArrowLeft className="size-4" /> All workspaces
    </Link>
  )
}

function ConversationList({ activeId, inInbox }: { activeId: number | null; inInbox: boolean }) {
  const [q, setQ] = useState('')
  const [archived, setArchived] = useState(false)
  const list = useQuery({ queryKey: ['workspaces', archived, q], queryFn: () => api.list({ archived, q }) })
  const inbox = useQuery({ queryKey: ['inbox-count'], queryFn: () => api.inbox(false), refetchInterval: 60_000 })
  const waiting = inbox.data?.items.filter((i) => i.status === 'done').length ?? 0
  const busy = inbox.data?.items.filter((i) => i.status === 'queued' || i.status === 'transcribing').length ?? 0
  return (
    <>
      <Link
        to="/workspace/inbox"
        className={clsx('flex items-center gap-2 rounded-xl border px-3 py-2.5 text-sm', inInbox ? 'border-accent/40 bg-accent/5' : 'border-line-soft bg-panel/80 hover:bg-panel-2')}
      >
        <Inbox className="size-4 text-accent" />
        <span className="font-medium">Recordings inbox</span>
        {(waiting > 0 || busy > 0) && (
          <span className="ml-auto rounded-md bg-accent/15 px-1.5 py-0.5 font-mono text-[0.6875rem] text-accent">{busy ? `${busy}…` : waiting}</span>
        )}
      </Link>
      <div className="relative">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-faint" />
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search workspaces" aria-label="Search workspaces" className="h-8 pl-8 text-xs" />
      </div>
      <nav className="space-y-0.5" aria-label="Workspaces">
        {list.isLoading ? (
          [0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12" />)
        ) : list.isError ? (
          <p className="text-xs text-danger">Couldn't load: {(list.error as Error).message}</p>
        ) : !list.data?.length ? (
          <p className="px-1 py-2 text-xs text-faint">{q ? 'Nothing matches.' : archived ? 'Nothing archived.' : 'No workspaces yet.'}</p>
        ) : (
          list.data.map((w) => (
            <Link
              key={w.id}
              to={`/workspace/${w.id}`}
              className={clsx('block rounded-lg px-3 py-2', w.id === activeId ? 'bg-panel-2 text-ink' : 'text-muted hover:bg-panel-2/60 hover:text-ink')}
            >
              <div className="truncate text-sm font-medium">{w.title}</div>
              <div className="truncate font-mono text-[0.6875rem] text-faint">
                {[w.organization, ago(w.updated_at)].filter(Boolean).join(' · ')}
              </div>
            </Link>
          ))
        )}
      </nav>
      <button type="button" onClick={() => setArchived((v) => !v)} className="px-1 text-xs text-faint hover:text-ink">
        {archived ? '← Back to current workspaces' : 'Show archived'}
      </button>
    </>
  )
}

function Welcome({ onNew, busy }: { onNew: () => void; busy: boolean }) {
  const features = [
    { Icon: MessagesSquare, title: 'Chat per event', desc: 'One conversation for each event, interview or project, saved for later.' },
    { Icon: FileAudio, title: 'Hours of audio and video', desc: 'Drop long recordings: they are cut into parts, transcribed and joined, with times.' },
    { Icon: Users, title: 'Speakers and quotes', desc: 'Match voices to names from the agenda; pull quotes checked word for word.' },
    { Icon: FileSignature, title: 'Articles and revisions', desc: 'Write in the house style, then ask for changes. Every version can be undone.' },
  ]
  return (
    <div className="space-y-6">
      <header>
        <Eyebrow>Editorial workspace</Eyebrow>
        <h1 className="display mt-2 text-4xl font-bold sm:text-5xl">From the event to the article</h1>
        <p className="mt-2 max-w-2xl text-muted">
          Share the event information, attach documents, transcribe the recordings and talk it through with the AI, then write the article, all in one place.
        </p>
      </header>
      <div className="grid gap-3 sm:grid-cols-2">
        {features.map(({ Icon, title, desc }) => (
          <div key={title} className="rounded-2xl border border-line-soft bg-panel/80 p-4">
            <div className="flex items-center gap-2 text-sm font-semibold"><Icon className="size-4 text-accent" />{title}</div>
            <p className="mt-1 text-sm text-muted">{desc}</p>
          </div>
        ))}
      </div>
      <Button variant="primary" icon={<Sparkles className="size-4" />} loading={busy} onClick={onNew}>Start a workspace</Button>
    </div>
  )
}

function WorkspaceView({ id }: { id: number }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const confirm = useConfirm()
  const [tab, setTab] = useState<'chat' | 'materials'>('chat')
  const [speakersOpen, setSpeakersOpen] = useState(false)
  const jobs = queue.useMediaJobs(id)
  const q = useQuery({
    queryKey: ['workspace', id],
    queryFn: () => api.get(id),
    refetchInterval: (query) => (query.state.data?.drafts.some((d) => d.status === 'queued' || d.status === 'running') ? 3000 : query.state.data?.drafts.some((d) => d.status === 'waiting') ? 30_000 : false),
  })
  const touched = () => qc.invalidateQueries({ queryKey: ['workspaces'] })

  const update = useMutation({
    mutationFn: (body: Parameters<typeof api.update>[1]) => api.update(id, body),
    onSuccess: (w) => {
      qc.setQueryData(['workspace', id], w)
      touched()
    },
    onError: (e: Error) => toast.error("It wasn't changed", { description: e.message }),
  })
  const remove = useMutation({
    mutationFn: () => api.remove(id),
    onSuccess: () => {
      touched()
      navigate('/workspace')
      toast.success('Workspace deleted')
    },
    onError: (e: Error) => toast.error("It wasn't deleted", { description: e.message }),
  })

  if (q.isLoading) return <Skeleton className="h-[70vh]" />
  if (q.isError || !q.data)
    return (
      <>
        <BackLink />
        <Empty icon={<MessagesSquare className="size-5" />} title="This workspace isn't available">{(q.error as Error)?.message ?? 'It may have been deleted.'}</Empty>
      </>
    )
  const w = q.data
  const uploading = jobs.some((j) => ['preparing', 'sending', 'waiting'].includes(j.status))
  const findSpeakers = () => {
    setSpeakersOpen(true)
    setTab('materials')
  }

  return (
    <div>
      <BackLink />
      <Header w={w} onRename={(title) => update.mutate({ title })} />
      <div className="mt-2 mb-3 flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg border border-line bg-panel p-0.5 xl:hidden" role="tablist">
          {(['chat', 'materials'] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className={clsx('rounded-md px-3 py-1 text-sm', tab === t ? 'bg-panel-2 font-medium text-ink' : 'text-muted')}>
              {t === 'chat' ? 'Chat' : `Materials (${w.item_list.length})`}
            </button>
          ))}
        </div>
        <div className="ml-auto flex gap-1.5">
          <Button size="sm" variant="ghost" icon={w.archived ? <ArchiveRestore className="size-3.5" /> : <Archive className="size-3.5" />} onClick={() => update.mutate({ archived: !w.archived })} tip={{ title: w.archived ? 'Bring back' : 'Archive', description: w.archived ? 'Move it back to the current list.' : 'Hide it from the list when the story is done. Nothing is deleted.' }}>
            {w.archived ? 'Unarchive' : 'Archive'}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon={<Trash2 className="size-3.5" />}
            disabled={uploading}
            disabledReason="A recording is still being transcribed here. Stop it first."
            onClick={async () => {
              if (await confirm({ title: `Delete “${w.title}”?`, body: 'The conversation, its materials and transcripts are deleted. Drafts already in the Potomac24 News Review stay there.', confirmLabel: 'Delete workspace', tone: 'danger', alternative: w.archived ? undefined : { label: 'Archive instead', onSelect: () => update.mutate({ archived: true }) } }))
                remove.mutate()
            }}
          >
            Delete
          </Button>
        </div>
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className={clsx('h-[calc(100dvh-13rem)] min-h-[520px] rounded-2xl border border-line-soft bg-panel/40 p-3 sm:p-4', tab !== 'chat' && 'hidden xl:block')}>
          <WorkspaceChat w={w} onFindSpeakers={findSpeakers} onChanged={touched} />
        </div>
        <div className={clsx('min-w-0 xl:max-h-[calc(100dvh-13rem)] xl:overflow-y-auto', tab !== 'materials' && 'hidden xl:block')}>
          <WorkspaceMaterials key={`${w.id}:${w.speakers.length}`} w={w} speakersOpen={speakersOpen} setSpeakersOpen={setSpeakersOpen} />
        </div>
      </div>
    </div>
  )
}

function Header({ w, onRename }: { w: WorkspaceT; onRename: (title: string) => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(w.title)
  const sub = [w.event_title && w.event_title !== w.title ? w.event_title : null, w.organization, w.event_date, w.location].filter(Boolean).join(' · ')
  return (
    <header>
      <Eyebrow>Workspace{w.archived ? ' · archived' : ''}</Eyebrow>
      {editing ? (
        <form
          className="mt-1 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (title.trim() && title.trim() !== w.title) onRename(title.trim())
            setEditing(false)
          }}
        >
          <Input autoFocus value={title} onChange={(e) => setTitle(e.target.value)} onBlur={() => setEditing(false)} maxLength={300} className="display h-11 text-2xl font-bold" aria-label="Workspace name" />
        </form>
      ) : (
        <Tip tip={{ title: 'Rename', description: 'Click to rename this workspace.' }}>
          <button type="button" onClick={() => { setTitle(w.title); setEditing(true) }} className="group mt-1 flex max-w-full items-center gap-2 text-left">
            <h1 className="display truncate text-3xl font-bold">{w.title}</h1>
            <PencilLine className="size-4 shrink-0 text-faint opacity-0 group-hover:opacity-100" />
          </button>
        </Tip>
      )}
      {sub && <p className="mt-1 truncate text-sm text-muted">{sub}</p>}
    </header>
  )
}
