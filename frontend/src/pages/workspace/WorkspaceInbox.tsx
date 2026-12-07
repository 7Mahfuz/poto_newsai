import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { CircleAlert, CircleCheck, Copy, Eye, FolderInput, HardDrive, Inbox, KeyRound, LoaderCircle, Mail, Plug, RefreshCw, RotateCcw, Smartphone, Trash2 } from 'lucide-react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Card, Empty, Field, Input, Select, Skeleton } from '../../components/ui'
import { useConfirm } from '../../lib/confirm'
import { ago, plural } from '../../lib/format'
import { longDuration } from '../../lib/mediaPlan'
import { API_BASE, bytes, ws as api } from '../../lib/workspace'
import type { InboxRecording } from '../../lib/workspace'
import { IconButton, Modal } from './shared'

const SOURCE = {
  api: { label: 'App or recorder', icon: Smartphone },
  drive: { label: 'Google Drive', icon: HardDrive },
  email: { label: 'Email', icon: Mail },
} as const

export function WorkspaceInbox() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const navigate = useNavigate()
  const [connect, setConnect] = useState(false)
  const [moving, setMoving] = useState<InboxRecording | null>(null)
  const [viewing, setViewing] = useState<InboxRecording | null>(null)
  const inbox = useQuery({
    queryKey: ['inbox'],
    queryFn: () => api.inbox(true),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.status === 'queued' || i.status === 'transcribing') ? 4000 : 30000),
  })
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['inbox'] })
    qc.invalidateQueries({ queryKey: ['inbox-count'] })
  }
  const check = useMutation({
    mutationFn: api.checkInbox,
    onSuccess: (r) => {
      refresh()
      const added = r.drive.added + r.email.added
      const errors = [r.drive.error, r.email.error].filter(Boolean)
      if (errors.length) toast.error('Some places couldn’t be checked', { description: errors.join(' ') })
      else if (!r.drive.enabled && !r.email.enabled) toast.info('No folder is connected yet', { description: 'Recordings sent by apps arrive by themselves. See Connect a recorder.' })
      else toast.success(added ? `${plural(added, 'new recording')}` : 'Nothing new', { description: added ? 'Transcribing now.' : 'Checked the Drive folder and the email folder.' })
    },
    onError: (e: Error) => toast.error('Checking failed', { description: e.message }),
  })
  const retry = useMutation({
    mutationFn: (id: number) => api.retryInbox(id),
    onSuccess: () => refresh(),
    onError: (e: Error) => toast.error("It didn't restart", { description: e.message }),
  })
  const remove = useMutation({
    mutationFn: (id: number) => api.removeInbox(id),
    onSuccess: () => refresh(),
    onError: (e: Error) => toast.error("It wasn't deleted", { description: e.message }),
  })

  const data = inbox.data
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="display text-2xl font-semibold">Recordings inbox</h2>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            Recordings that arrive by themselves from phones, recorder apps, a Google Drive folder or email. They're transcribed straight away; move each one into a workspace to work on it.
          </p>
        </div>
        <div className="flex gap-2">
          <Button icon={<RefreshCw className={clsx('size-4', check.isPending && 'animate-spin')} />} onClick={() => check.mutate()} disabled={check.isPending} tip={{ title: 'Check now', description: 'Look in the Google Drive folder and the email folder for new recordings.' }}>
            Check now
          </Button>
          <Button variant="primary" icon={<Plug className="size-4" />} onClick={() => setConnect(true)}>Connect a recorder</Button>
        </div>
      </div>

      {data && (
        <div className="flex flex-wrap gap-2 text-xs">
          <Status ok={data.drive_enabled} label="Google Drive folder" />
          <Status ok={data.email_enabled} label="Email folder" />
          <Status ok={data.ffmpeg} label="Long recordings (ffmpeg)" offText="only files up to 19 MB" />
        </div>
      )}

      {inbox.isLoading ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />)}</div>
      ) : inbox.isError ? (
        <p className="text-sm text-danger">Couldn't load the inbox: {(inbox.error as Error).message}</p>
      ) : !data?.items.length ? (
        <Empty icon={<Inbox className="size-5" />} title="Nothing waiting" action={<Button onClick={() => setConnect(true)} icon={<Plug className="size-4" />}>Connect a recorder</Button>}>
          New recordings show up here by themselves. To add a file from this computer, open a workspace and use Add files instead.
        </Empty>
      ) : (
        <ul className="space-y-2">
          {data.items.map((r) => {
            const S = SOURCE[r.source]
            const busy = r.status === 'queued' || r.status === 'transcribing'
            return (
              <li key={r.id}>
                <Card className="flex flex-wrap items-start gap-3 p-4">
                  <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-panel-2 text-muted"><S.icon className="size-4" /></span>
                  <div className="min-w-0 flex-1 basis-64">
                    <div className="font-medium">{r.title}</div>
                    <div className="mt-0.5 font-mono text-[0.6875rem] text-faint">
                      {[S.label + (r.sender && r.source !== 'drive' ? ` · ${r.sender}` : ''), ago(r.received_at), bytes(r.size), longDuration(r.duration_seconds)].filter(Boolean).join(' · ')}
                    </div>
                    <p className={clsx('mt-1.5 text-sm', r.status === 'failed' ? 'text-danger' : 'text-muted')}>
                      {busy ? (
                        <span className="inline-flex items-center gap-1.5">
                          <LoaderCircle className="size-3.5 animate-spin text-accent" />
                          {r.status === 'queued' ? 'Waiting to be transcribed…' : `${r.step ?? 'Transcribing'}…`}
                        </span>
                      ) : r.status === 'failed' ? (
                        <>
                          <CircleAlert className="mr-1 inline size-3.5" />
                          {r.error}
                        </>
                      ) : (
                        <span className="line-clamp-2">{r.preview}</span>
                      )}
                    </p>
                    {r.status === 'done' && <p className="mt-1 font-mono text-[0.6875rem] text-faint">{r.words.toLocaleString()} words{r.transcribed_with ? ` · ${r.transcribed_with}` : ''}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    {r.status === 'done' && (
                      <>
                        <IconButton label="Read" onClick={() => setViewing(r)}><Eye className="size-4" /></IconButton>
                        <Button size="sm" variant="primary" icon={<FolderInput className="size-3.5" />} onClick={() => setMoving(r)}>Move to workspace</Button>
                      </>
                    )}
                    {r.status === 'failed' && (
                      <Button size="sm" icon={<RotateCcw className="size-3.5" />} loading={retry.isPending && retry.variables === r.id} onClick={() => retry.mutate(r.id)} tip={{ title: 'Try again', description: r.parts_done ? `Carries on from part ${r.parts_done + 1}; what's done is kept.` : 'Transcribe it again.' }}>
                        Try again
                      </Button>
                    )}
                    <IconButton
                      label="Delete"
                      danger
                      disabled={r.status === 'transcribing'}
                      disabledReason="Wait until it's finished."
                      onClick={async () => {
                        if (await confirm({ title: `Delete “${r.title}”?`, body: 'The transcript is deleted from the inbox. The original stays wherever it was recorded.', confirmLabel: 'Delete', tone: 'danger' }))
                          remove.mutate(r.id)
                      }}
                    >
                      <Trash2 className="size-4" />
                    </IconButton>
                  </div>
                </Card>
              </li>
            )
          })}
        </ul>
      )}

      <ConnectDialog open={connect} onClose={() => setConnect(false)} driveOn={Boolean(data?.drive_enabled)} emailOn={Boolean(data?.email_enabled)} />
      <MoveDialog rec={moving} onClose={() => setMoving(null)} onMoved={(wsId) => { refresh(); qc.invalidateQueries({ queryKey: ['workspaces'] }); navigate(`/workspace/${wsId}`) }} />
      <ReadDialog rec={viewing} onClose={() => setViewing(null)} />
    </div>
  )
}

function Status({ ok, label, offText = 'not set up' }: { ok: boolean; label: string; offText?: string }) {
  return (
    <span className={clsx('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1', ok ? 'border-success/25 bg-success/5 text-success' : 'border-line text-faint')}>
      {ok ? <CircleCheck className="size-3.5" /> : <CircleAlert className="size-3.5" />} {label}: {ok ? 'on' : offText}
    </span>
  )
}

function MoveDialog({ rec, onClose, onMoved }: { rec: InboxRecording | null; onClose: () => void; onMoved: (wsId: number) => void }) {
  const list = useQuery({ queryKey: ['workspaces', false, ''], queryFn: () => api.list(), enabled: Boolean(rec) })
  const [target, setTarget] = useState<string>('new')
  const [title, setTitle] = useState('')
  const move = useMutation({
    mutationFn: () => api.moveInbox(rec!.id, target === 'new' ? { new_workspace_title: title.trim() || rec!.title } : { workspace_id: Number(target) }),
    onSuccess: (r) => {
      toast.success('Moved', { description: 'The transcript is now in the workspace.' })
      onClose()
      onMoved(r.workspace_id)
    },
    onError: (e: Error) => toast.error("It wasn't moved", { description: e.message }),
  })
  return (
    <Modal open={Boolean(rec)} title="Move to a workspace" onClose={onClose}>
      {rec && (
        <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); move.mutate() }}>
          <Field label="Into">
            <Select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="new">A new workspace</option>
              {(list.data ?? []).map((w) => <option key={w.id} value={w.id}>{w.title}</option>)}
            </Select>
          </Field>
          {target === 'new' && (
            <Field label="Name of the new workspace">
              <Input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={rec.title} maxLength={300} />
            </Field>
          )}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant="primary" loading={move.isPending}>Move</Button>
          </div>
        </form>
      )}
    </Modal>
  )
}

function ReadDialog({ rec, onClose }: { rec: InboxRecording | null; onClose: () => void }) {
  const full = useQuery({ queryKey: ['inbox-item', rec?.id], queryFn: () => api.inboxItem(rec!.id), enabled: Boolean(rec) })
  return (
    <Modal open={Boolean(rec)} title={rec?.title ?? ''} onClose={onClose} wide>
      <div className="p-5">
        {full.isLoading ? <Skeleton className="h-64" /> : <pre className="max-h-[65vh] overflow-y-auto font-sans text-sm whitespace-pre-wrap">{full.data?.text}</pre>}
      </div>
    </Modal>
  )
}

function Copyable({ text, label }: { text: string; label: string }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-line-soft bg-panel-2/50 px-3 py-2">
      <code className="min-w-0 flex-1 truncate font-mono text-xs">{text}</code>
      <button
        type="button"
        aria-label={`Copy ${label}`}
        onClick={() => navigator.clipboard.writeText(text).then(() => toast.success(`${label} copied`), () => toast.error("Couldn't copy"))}
        className="rounded-md p-1 text-faint hover:bg-panel-2 hover:text-ink"
      >
        <Copy className="size-3.5" />
      </button>
    </div>
  )
}

function Way({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-line-soft p-4">
      <h3 className="flex items-center gap-2 text-sm font-semibold"><span className="text-accent">{icon}</span>{title}</h3>
      <div className="mt-2 space-y-2 text-sm text-muted">{children}</div>
    </section>
  )
}

function ConnectDialog({ open, onClose, driveOn, emailOn }: { open: boolean; onClose: () => void; driveOn: boolean; emailOn: boolean }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const keys = useQuery({ queryKey: ['ingest-keys'], queryFn: api.keys, enabled: open })
  const [name, setName] = useState('')
  const [fresh, setFresh] = useState<string | null>(null)
  const create = useMutation({
    mutationFn: () => api.createKey(name.trim()),
    onSuccess: (k) => {
      setFresh(k.token)
      setName('')
      qc.invalidateQueries({ queryKey: ['ingest-keys'] })
    },
    onError: (e: Error) => toast.error("The key wasn't made", { description: e.message }),
  })
  const revoke = useMutation({
    mutationFn: (id: number) => api.revokeKey(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['ingest-keys'] }),
    onError: (e: Error) => toast.error("The key wasn't removed", { description: e.message }),
  })
  const endpoint = `${API_BASE}/api/ingest/recordings`
  return (
    <Modal open={open} title="Connect a recorder" onClose={() => { setFresh(null); onClose() }} wide>
      <div className="space-y-4 p-5">
        <Way icon={<HardDrive className="size-4" />} title={`Google Drive folder ${driveOn ? '(on)' : '(not set up)'}`}>
          <p>Works with almost any phone or recorder app: save or share the recording into the shared “NewsAI inbox” folder. NewsAI checks it when this page opens, when you press Check now, and every hour.</p>
          <p>Plaud, Otter and Fireflies: in Zapier (free plan), make a Zap “New recording → Google Drive: upload file” into that folder.</p>
          {!driveOn && <p className="text-xs text-faint">To switch it on, the server needs DRIVE_INBOX_FOLDER_ID and DRIVE_SERVICE_ACCOUNT_JSON (see .env.example).</p>}
        </Way>
        <Way icon={<Mail className="size-4" />} title={`Email ${emailOn ? '(on)' : '(not set up)'}`}>
          <p>Forward or email a recording (up to 25 MB) to the newsroom mailbox, into the recordings folder.</p>
          {!emailOn && <p className="text-xs text-faint">To switch it on, the server needs RECORDINGS_IMAP_FOLDER (and the NEWSLETTER_IMAP_* login).</p>}
        </Way>
        <Way icon={<KeyRound className="size-4" />} title="Apps and automations (API key)">
          <p>For the Potomac24 mobile app, a paid Zapier plan, Make or any developer: send recordings to this address with a key.</p>
          <Copyable text={endpoint} label="Address" />
          <details className="text-xs">
            <summary className="cursor-pointer text-faint hover:text-ink">How to send (for developers)</summary>
            <pre className="mt-2 overflow-x-auto rounded-lg bg-panel-2/60 p-3 font-mono text-[0.6875rem] leading-relaxed">{`POST ${endpoint}
Authorization: Bearer <key>
Content-Type: application/json

{ "title": "Interview with the mayor",
  "filename": "mayor.m4a",
  "data_base64": "<audio, up to 25 MB>",      // or
  "audio_url": "https://… (up to 1 GB)",      // or
  "transcript_text": "already transcribed text",
  "recorded_at": "2026-12-07T18:30:00Z",
  "external_id": "your-id (sent twice = added once)" }`}</pre>
          </details>
          {fresh && (
            <div className="rounded-lg border border-success/30 bg-success/5 p-3">
              <p className="mb-2 text-xs font-medium text-success">New key. Copy it now: it is shown only once.</p>
              <Copyable text={fresh} label="Key" />
            </div>
          )}
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (name.trim()) create.mutate() }}>
            <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Who is it for? e.g. Potomac24 app, Sarah's phone" maxLength={120} className="h-9" />
            <Button type="submit" size="sm" loading={create.isPending} disabled={!name.trim()} disabledReason="Name the key first.">Make key</Button>
          </form>
          {(keys.data ?? []).length > 0 && (
            <ul className="divide-y divide-line-soft rounded-lg border border-line-soft">
              {keys.data!.map((k) => (
                <li key={k.id} className="flex items-center gap-2 px-3 py-2 text-xs">
                  <KeyRound className="size-3.5 text-faint" />
                  <span className="font-medium text-ink">{k.name}</span>
                  <code className="font-mono text-faint">{k.prefix}…</code>
                  <span className="ml-auto text-faint">{k.last_used_at ? `used ${ago(k.last_used_at)}` : 'never used'}</span>
                  <IconButton
                    label="Remove key"
                    danger
                    onClick={async () => {
                      if (await confirm({ title: `Remove the key “${k.name}”?`, body: 'Anything still using it can no longer send recordings.', confirmLabel: 'Remove key', tone: 'danger' }))
                        revoke.mutate(k.id)
                    }}
                  >
                    <Trash2 className="size-3.5" />
                  </IconButton>
                </li>
              ))}
            </ul>
          )}
        </Way>
        <Way icon={<Smartphone className="size-4" />} title="Classic recorders (Sony, Zoom, Tascam, Olympus)">
          <p>These have no internet connection. Plug the recorder in and drag the files into a workspace (Add files): long recordings are cut and transcribed in the browser.</p>
        </Way>
      </div>
    </Modal>
  )
}
