import { useMutation } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { useState } from 'react'
import type { ReactNode } from 'react'
import { BrandLogo } from '../components/BrandLogo'
import { ThemeToggle } from '../components/ThemeToggle'
import { Button, Field, Input } from '../components/ui'
import { api, auth } from '../lib/api'
import { useCanEmail } from '../lib/users'
import { WIRE_SOURCES as WIRE } from '../lib/wire'

export function Login({ onLogin }: { onLogin: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [forgot, setForgot] = useState(false)
  const canEmail = useCanEmail()
  const login = useMutation({
    mutationFn: () => api.login(email, password),
    onSuccess: (r) => {
      auth.set(r.token)
      onLogin()
    },
  })

  if (forgot) return <Forgot email={email} onBack={() => setForgot(false)} />
  return (
    <SignInFrame title="Editor's desk" intro="Sign in with your NewsAI account.">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          login.mutate()
        }}
        className="space-y-4 rounded-2xl border border-line-soft bg-panel/90 p-6 backdrop-blur"
      >
        <Field label="Email">
          <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required autoFocus />
        </Field>
        <Field label="Password">
          <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        </Field>
        {login.error && <p role="alert" className="text-sm text-danger">{login.error.message}</p>}
        <Button
          type="submit"
          variant="primary"
          className="w-full"
          loading={login.isPending}
          tip={{ title: 'Sign in', description: "Authenticate and open the NewsAI editor's desk.", effect: 'hero' }}
        >
          Sign in
        </Button>
        {canEmail ? (
          <button type="button" onClick={() => setForgot(true)} className="block w-full text-center text-sm text-muted underline-offset-4 hover:text-ink hover:underline">
            Forgot your password?
          </button>
        ) : (
          <p className="text-center text-xs text-faint">Forgot your password? Ask an admin to set a new one.</p>
        )}
      </form>
    </SignInFrame>
  )
}

function Forgot({ email: typed, onBack }: { email: string; onBack: () => void }) {
  const [email, setEmail] = useState(typed)
  const send = useMutation({ mutationFn: () => api.forgotPassword(email) })
  return (
    <SignInFrame title="Forgot password" intro="We email you a link to set a new one.">
      <form
        onSubmit={(e) => {
          e.preventDefault()
          send.mutate()
        }}
        className="space-y-4 rounded-2xl border border-line-soft bg-panel/90 p-6 backdrop-blur"
      >
        {send.isSuccess ? (
          <p role="status" className="text-sm">
            If <strong className="break-all">{email}</strong> has an account, a link is on its way. It works for 1 hour. Check
            your spam folder too. Nothing there? Ask an admin.
          </p>
        ) : (
          <>
            <Field label="Email">
              <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required autoFocus />
            </Field>
            {send.error && <p role="alert" className="text-sm text-danger">{send.error.message}</p>}
            <Button type="submit" variant="primary" className="w-full" loading={send.isPending}>Email me a link</Button>
          </>
        )}
        <Button type="button" variant="ghost" className="w-full" onClick={onBack}>Back to sign in</Button>
      </form>
    </SignInFrame>
  )
}

/** The page around the sign-in, forgot and set password forms. */
export function SignInFrame({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <div className="press-bg relative grid min-h-full place-items-center overflow-hidden px-4 py-16">
      <ThemeToggle className="absolute right-4 top-4 z-10" />
      {/* Wire ticker: the outlets feeding the desk, drifting past like a teleprinter line */}
      <div className="pointer-events-none absolute inset-x-0 top-16 overflow-hidden opacity-60" aria-hidden>
        <motion.div
          className="flex w-max gap-10 font-mono text-xs tracking-[0.3em] text-faint"
          animate={{ x: ['0%', '-50%'] }}
          transition={{ duration: 40, ease: 'linear', repeat: Infinity }}
        >
          {[...WIRE, ...WIRE, ...WIRE, ...WIRE].map((w, i) => (
            <span key={i} className="flex items-center gap-10">{w}<span className="text-accent">◆</span></span>
          ))}
        </motion.div>
      </div>

      <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.5 }} className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <BrandLogo className="mx-auto h-14" />
          <h1 className="display mt-5 text-4xl font-bold">{title}</h1>
          <p className="mt-2 text-sm text-muted">{intro}</p>
        </div>
        {children}
      </motion.div>
    </div>
  )
}
