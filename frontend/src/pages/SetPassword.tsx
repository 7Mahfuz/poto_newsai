import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { Button, Field, Input } from '../components/ui'
import { api } from '../lib/api'
import { MIN_PASSWORD } from '../lib/users'
import { SignInFrame } from './Login'

/** Opened from an invite or "Forgot password" email. The link's token is after the "#". */
export function SetPassword({ onDone }: { onDone: (token: string | null) => void }) {
  const [token] = useState(() => window.location.hash.slice(1))
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const save = useMutation({ mutationFn: () => api.setPassword(token, password), onSuccess: (r) => onDone(r.token) })
  const problem = password.length < MIN_PASSWORD ? `The password needs at least ${MIN_PASSWORD} characters.`
    : password !== again ? 'The two passwords are not the same.' : undefined
  return (
    <SignInFrame title="Choose a password" intro="You are signed in right after.">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (!problem) save.mutate()
        }}
        className="space-y-4 rounded-2xl border border-line-soft bg-panel/90 p-6 backdrop-blur"
      >
        {token ? (
          <>
            <Field label="New password" hint={`At least ${MIN_PASSWORD} characters`}>
              <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" maxLength={200} autoFocus />
            </Field>
            <Field label="New password again">
              <Input type="password" value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="new-password" maxLength={200} />
            </Field>
            {again && password !== again && <p className="text-sm text-danger">The two passwords are not the same.</p>}
            {save.error && <p role="alert" className="text-sm text-danger">{save.error.message}</p>}
            <Button type="submit" variant="primary" className="w-full" loading={save.isPending} disabled={Boolean(problem)} disabledReason={problem}
              tip={{ title: 'Save and sign in', description: 'Your other devices are signed out.' }}>
              Save and sign in
            </Button>
          </>
        ) : (
          <p className="text-sm">This link is not complete. Open it again from the email, or ask for a new one.</p>
        )}
        <Button type="button" variant="ghost" className="w-full" onClick={() => onDone(null)}>Back to sign in</Button>
      </form>
    </SignInFrame>
  )
}
