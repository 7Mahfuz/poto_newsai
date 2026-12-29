import { useMutation } from '@tanstack/react-query'
import { LogOut, UserRound } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'
import { api, auth } from '../lib/api'
import type { Me } from '../lib/types'
import { MIN_PASSWORD, ROLE_LABEL, useMe } from '../lib/users'
import { Dialog } from './Dialog'
import { Tip } from './Tooltip'
import { Button, Field, Input } from './ui'

/** Bottom of the sidebar: who is signed in (opens My account) and Sign out. */
export function AccountMenu({ onLogout }: { onLogout: () => void }) {
  const me = useMe().data
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-2 shrink-0 border-t border-line-soft pt-2">
      {me && (
        <Tip tip={{ title: 'My account', description: 'See your account and change your password.', side: 'right' }}>
          <button onClick={() => setOpen(true)} className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left hover:bg-panel-2/50">
            <UserRound className="size-[18px] shrink-0 text-faint" />
            <span className="min-w-0">
              <span className="block truncate text-sm text-ink">{me.name}</span>
              <span className="block text-xs text-faint">{ROLE_LABEL[me.role]}</span>
            </span>
          </button>
        </Tip>
      )}
      <Tip tip={{ title: 'Sign out', description: 'Close your session and return to the login screen.', side: 'right' }}>
        <button onClick={onLogout} className="flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-faint hover:bg-panel-2/50 hover:text-ink">
          <LogOut className="size-[18px]" /> Sign out
        </button>
      </Tip>
      <Dialog open={open} title="My account" onClose={() => setOpen(false)}>
        {me && <MyAccount me={me} onDone={() => setOpen(false)} />}
      </Dialog>
    </div>
  )
}

function MyAccount({ me, onDone }: { me: Me; onDone: () => void }) {
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [again, setAgain] = useState('')
  const change = useMutation({
    mutationFn: () => api.changePassword(current, next),
    onSuccess: (r) => {
      auth.set(r.token)
      toast.success('Password changed', { description: 'Your other devices are signed out.' })
      onDone()
    },
  })
  const problem = !current ? 'Enter your current password.'
    : next.length < MIN_PASSWORD ? `The new password needs at least ${MIN_PASSWORD} characters.`
    : next !== again ? 'The two new passwords are not the same.' : undefined

  return (
    <div className="space-y-5 overflow-y-auto px-6 py-5">
      <div className="text-sm">
        <p className="font-medium">{me.name}</p>
        <p className="break-all text-muted">{me.email}</p>
        <p className="mt-1 text-xs text-faint">{ROLE_LABEL[me.role]}</p>
      </div>
      {me.built_in ? (
        <p className="rounded-xl border border-line-soft bg-panel-2/60 px-4 py-3 text-sm text-muted">
          This is the main account. Its email and password are in the server settings (ADMIN_EMAIL and ADMIN_PASSWORD), so
          change them there.
        </p>
      ) : (
        <form
          className="space-y-4 border-t border-line-soft pt-5"
          onSubmit={(e: FormEvent) => {
            e.preventDefault()
            if (!problem) change.mutate()
          }}
        >
          <h3 className="text-sm font-semibold">Change password</h3>
          <input type="email" value={me.email} autoComplete="username" readOnly hidden />
          <Field label="Current password">
            <Input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" />
          </Field>
          <Field label="New password" hint={`At least ${MIN_PASSWORD} characters`}>
            <Input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" maxLength={200} />
          </Field>
          <Field label="New password again">
            <Input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" maxLength={200} />
          </Field>
          {again && next !== again && <p className="text-sm text-danger">The two new passwords are not the same.</p>}
          {change.error && <p role="alert" className="text-sm text-danger">{change.error.message}</p>}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onDone}>Cancel</Button>
            <Button type="submit" variant="primary" loading={change.isPending} disabled={Boolean(problem)} disabledReason={problem}
              tip={{ title: 'Change password', description: 'You stay signed in here; other devices are signed out.' }}>
              Change password
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}
