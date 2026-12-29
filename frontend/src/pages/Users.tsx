import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Copy, Mail, Pencil, Sparkles, Trash2, UserPlus, Users as UsersIcon } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Dialog } from '../components/Dialog'
import { Button, Card, Empty, Field, Input, PageHeader, Skeleton, Toggle } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { ago } from '../lib/format'
import type { Me, Role, User } from '../lib/types'
import { MIN_PASSWORD, ROLE_HELP, ROLE_LABEL, canManageUsers, makePassword, rolesFor, useCanEmail, useMe } from '../lib/users'

const ROLE_STYLE: Record<Role, string> = {
  master: 'text-accent bg-accent/10 border-accent/25',
  admin: 'text-info bg-info/10 border-info/25',
  user: 'text-muted bg-panel-2 border-line',
}

export function Users() {
  const me = useMe()
  if (me.isError) return <Problem message={me.error.message} retry={() => me.refetch()} />
  if (!me.data) return <Skeleton className="h-40" />
  if (!canManageUsers(me.data.role)) return <Navigate to="/" replace />
  return <UserList me={me.data} />
}

function UserList({ me }: { me: Me }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const users = useQuery({ queryKey: ['users'], queryFn: api.users })
  const [dialog, setDialog] = useState<User | 'new' | null>(null)
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['users'] })
    qc.invalidateQueries({ queryKey: ['me'] })
  }
  const setActive = useMutation({
    mutationFn: ({ user, active }: { user: User; active: boolean }) => api.updateUser(user.id, { active }),
    onSuccess: (u) => toast.success(u.active ? `${u.name} can sign in again` : `${u.name} is switched off and signed out`),
    onError: (e) => toast.error("The change wasn't saved", { description: e.message }),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: (user: User) => api.deleteUser(user.id),
    onSuccess: (_, u) => toast.success(`${u.name} was deleted`),
    onError: (e) => toast.error("The account wasn't deleted", { description: e.message }),
    onSettled: refresh,
  })

  const canEmail = useCanEmail()
  const emailLink = useMutation({
    mutationFn: (user: User) => api.emailLink(user.id),
    onSuccess: (_, u) => toast.success(u.last_login_at ? `Password link sent to ${u.email}` : `Invite sent to ${u.email}`),
    onError: (e) => toast.error("The email wasn't sent", { description: e.message }),
  })

  const toggle = async (user: User, active: boolean) => {
    if (!active && !(await confirm({
      title: `Switch off ${user.name}?`,
      body: 'They are signed out at once and can’t sign in until you switch them back on. Their work stays.',
      confirmLabel: 'Switch off',
    }))) return
    setActive.mutate({ user, active })
  }
  const del = async (user: User) => {
    const ok = await confirm({
      title: `Delete ${user.name}?`,
      body: `${user.email} is signed out and the account is gone for good. Drafts and other work they did stay.`,
      confirmLabel: 'Delete account',
      tone: 'danger',
      alternative: user.active ? { label: 'Switch off instead', onSelect: () => setActive.mutate({ user, active: false }) } : undefined,
    })
    if (ok) remove.mutate(user)
  }

  const add = (
    <Button variant="primary" icon={<UserPlus className="size-4" />} onClick={() => setDialog('new')}
      tip={{ title: 'Add a user', description: 'Make an account with an email, a password and a role.' }}>
      Add user
    </Button>
  )
  return (
    <>
      <PageHeader eyebrow="Setup" title="Users" actions={add}>
        Who can sign in to NewsAI, and what they may do.
      </PageHeader>
      {users.isError ? (
        <Problem message={users.error.message} retry={() => users.refetch()} />
      ) : !users.data ? (
        <div className="space-y-3" aria-busy="true">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-20" />)}</div>
      ) : users.data.length === 0 ? (
        <Empty icon={<UsersIcon className="size-5" />} title="No users yet" action={add}>Add the people who work with you.</Empty>
      ) : (
        <Card>
          <ul className="divide-y divide-line-soft">
            {users.data.map((u) => {
              const self = u.id === me.id
              return (
                <li key={u.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-4">
                  <div className={clsx('min-w-0 flex-1 basis-56', !u.active && 'opacity-55')}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{u.name}</span>
                      <span className={clsx('rounded-full border px-2 py-0.5 text-xs', ROLE_STYLE[u.role])}>{ROLE_LABEL[u.role]}</span>
                      {self && <span className="text-xs text-faint">You</span>}
                      {!u.active && <span className="text-xs text-danger">Switched off</span>}
                    </div>
                    <div className="truncate text-sm text-muted">{u.email}</div>
                    <div className="text-xs text-faint">
                      {u.built_in ? 'Set on the server. It can’t be changed here.'
                        : u.last_login_at ? `Last signed in ${ago(u.last_login_at)}` : 'Has not signed in yet'}
                    </div>
                  </div>
                  {!u.built_in && (
                    <div className="flex items-center gap-2">
                      {!self && (
                        <Toggle checked={u.active} onChange={(v) => toggle(u, v)} label={`${u.name} can sign in`}
                          tip={{ title: u.active ? 'Can sign in' : 'Switched off', description: u.active ? 'Switch off to sign them out and stop them signing in.' : 'Switch on to let them sign in again.' }} />
                      )}
                      {!self && canEmail && u.active && (
                        <Button size="sm" variant="ghost" icon={<Mail className="size-3.5" />} onClick={() => emailLink.mutate(u)}
                          loading={emailLink.isPending && emailLink.variables?.id === u.id}
                          tip={u.last_login_at
                            ? { title: 'Email a password link', description: 'They get a link to set a new password. It works once, for 1 hour.' }
                            : { title: 'Send the invite again', description: 'They get a link to choose their password. It works once, for 7 days.' }}>
                          {u.last_login_at ? 'Password link' : 'Send invite'}
                        </Button>
                      )}
                      <Button size="sm" icon={<Pencil className="size-3.5" />} onClick={() => setDialog(u)}
                        tip={{ title: 'Edit', description: self ? 'Change your name or email.' : 'Change the name, email or role, or set a new password.' }}>
                        Edit
                      </Button>
                      {!self && (
                        <Button size="sm" variant="ghost" aria-label={`Delete ${u.name}`} icon={<Trash2 className="size-4" />} onClick={() => del(u)}
                          loading={remove.isPending && remove.variables?.id === u.id}
                          tip={{ title: 'Delete', description: 'Remove this account for good.' }} />
                      )}
                    </div>
                  )}
                </li>
              )
            })}
          </ul>
        </Card>
      )}
      <Dialog open={dialog !== null} title={dialog === 'new' ? 'Add user' : `Edit ${dialog?.name ?? ''}`} onClose={() => setDialog(null)}>
        {dialog && (
          <UserForm user={dialog === 'new' ? null : dialog} me={me} onClose={() => setDialog(null)}
            onSaved={() => {
              refresh()
              setDialog(null)
            }} />
        )}
      </Dialog>
    </>
  )
}

function UserForm({ user, me, onClose, onSaved }: { user: User | null; me: Me; onClose: () => void; onSaved: () => void }) {
  const self = user?.id === me.id
  const [name, setName] = useState(user?.name ?? '')
  const [email, setEmail] = useState(user?.email ?? '')
  const [role, setRole] = useState<Role>(user?.role ?? 'user')
  const [password, setPassword] = useState('')
  const canEmail = useCanEmail()
  const [byHand, setByHand] = useState(false)
  const invite = !user && canEmail && !byHand
  const save = useMutation({
    mutationFn: () =>
      user
        ? api.updateUser(user.id, { name, email, ...(self ? {} : { role }), ...(password ? { password } : {}) })
        : api.addUser({ name, email, role, ...(invite ? {} : { password }) }),
    onSuccess: (u) => {
      if (u.email_error) toast.error(`${u.name} was added, but the invite wasn't sent`, { description: `${u.email_error} Use Send invite in the list to try again.` })
      else if (invite) toast.success(`Invite sent to ${u.email}`)
      else toast.success(user ? `${u.name} was saved` : `${u.name} can now sign in`, {
        description: password ? 'Give them the email and password. The password is not shown again.' : undefined,
      })
      onSaved()
    },
  })
  const problem = !name.trim() ? 'Enter a name.'
    : !email.trim() ? 'Enter an email address.'
    : !invite && (!user || password) && password.length < MIN_PASSWORD ? `The password needs at least ${MIN_PASSWORD} characters.` : undefined
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${window.location.origin}\nEmail: ${email.trim().toLowerCase()}\nPassword: ${password}`)
      toast.success('Sign-in details copied')
    } catch {
      toast.error("Couldn't copy", { description: 'Select the password and copy it by hand.' })
    }
  }

  return (
    <form
      className="space-y-4 overflow-y-auto px-6 py-5"
      onSubmit={(e: FormEvent) => {
        e.preventDefault()
        if (!problem) save.mutate()
      }}
    >
      <Field label="Name">
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="off" />
      </Field>
      <Field label="Email" hint="They sign in with this.">
        <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} maxLength={254} autoComplete="off" />
      </Field>
      {self ? (
        <p className="text-sm text-muted">Your role is {ROLE_LABEL[me.role]}. Only another admin can change it. Change your password under My account.</p>
      ) : (
        <>
          <fieldset className="space-y-2">
            <legend className="mb-1.5 text-[0.8125rem] font-medium text-muted">Role</legend>
            {rolesFor(me.role).map((r) => (
              <label key={r} className={clsx('flex cursor-pointer gap-3 rounded-lg border px-3 py-2.5', role === r ? 'border-accent/60 bg-accent/5' : 'border-line hover:border-faint')}>
                <input type="radio" name="role" checked={role === r} onChange={() => setRole(r)} className="mt-1 accent-(--c-accent)" />
                <span>
                  <span className="block text-sm font-medium">{ROLE_LABEL[r]}</span>
                  <span className="block text-xs text-muted">{ROLE_HELP[r]}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {!user && canEmail && (
            <label className="flex cursor-pointer items-start gap-3 text-sm">
              <input type="checkbox" checked={!byHand} onChange={(e) => setByHand(!e.target.checked)} className="mt-1 accent-(--c-accent)" />
              <span>
                Email them an invite
                <span className="block text-xs text-muted">They choose their own password. Untick to set one for them.</span>
              </span>
            </label>
          )}
          {!invite && <div className="space-y-2">
            <Field label={user ? 'New password (optional)' : 'Password'}
              hint={user ? 'Leave empty to keep the password they have. A new one signs them out everywhere.' : `At least ${MIN_PASSWORD} characters. They can change it under My account.`}>
              <Input value={password} onChange={(e) => setPassword(e.target.value)} maxLength={200} autoComplete="off" spellCheck={false} className="font-mono" />
            </Field>
            <div className="flex flex-wrap gap-2">
              <Button type="button" size="sm" icon={<Sparkles className="size-3.5" />} onClick={() => setPassword(makePassword())}
                tip={{ title: 'Make a password', description: 'Fill in a strong random password.' }}>
                Make one for me
              </Button>
              <Button type="button" size="sm" variant="ghost" icon={<Copy className="size-3.5" />} onClick={copy} disabled={Boolean(problem) || !password}
                disabledReason={problem ?? 'Enter a password first.'}
                tip={{ title: 'Copy sign-in details', description: 'Copy the web address, email and password to send to them.' }}>
                Copy sign-in details
              </Button>
            </div>
          </div>}
        </>
      )}
      {save.error && <p role="alert" className="text-sm text-danger">{save.error.message}</p>}
      <div className="flex justify-end gap-2 border-t border-line-soft pt-4">
        <Button type="button" variant="ghost" onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="primary" loading={save.isPending} disabled={Boolean(problem)} disabledReason={problem}
          tip={{ title: user ? 'Save changes' : 'Add user', description: user ? 'Changes apply at once.' : invite ? 'They get an email with a link to choose their password.' : 'They can sign in right away.' }}>
          {user ? 'Save changes' : invite ? 'Add and send invite' : 'Add user'}
        </Button>
      </div>
    </form>
  )
}

function Problem({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div role="alert" className="rounded-xl border border-danger/30 bg-danger/8 px-4 py-3 text-sm">
      <p>{message}</p>
      <Button size="sm" className="mt-3" onClick={retry}>Try again</Button>
    </div>
  )
}
