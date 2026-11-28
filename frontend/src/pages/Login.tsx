import { useMutation } from '@tanstack/react-query'
import { motion } from 'motion/react'
import { useState } from 'react'
import { ThemeToggle } from '../components/ThemeToggle'
import { Button, Field, Input } from '../components/ui'
import { api, auth } from '../lib/api'

const WIRE = [
  'NPR', 'CBS NEWS', 'NBC NEWS', 'ABC NEWS', 'NASA', 'PBS NEWSHOUR', 'SEC', 'NOAA', 'WHITE HOUSE', 'NYT',
]

export function Login({ onLogin }: { onLogin: () => void }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const login = useMutation({
    mutationFn: () => api.login(email, password),
    onSuccess: (r) => {
      auth.set(r.token)
      onLogin()
    },
  })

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
          <div className="mx-auto grid size-12 place-items-center rounded-xl bg-accent text-on-accent">
            <span className="display text-2xl font-extrabold">N</span>
          </div>
          <h1 className="display mt-5 text-4xl font-bold">Editor's desk</h1>
          <p className="mt-2 text-sm text-muted">Sign in to review today's AI drafts.</p>
        </div>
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
          {login.error && <p className="text-sm text-danger">{login.error.message}</p>}
          <Button
            type="submit"
            variant="primary"
            className="w-full"
            loading={login.isPending}
            tip={{ title: 'Sign in', description: "Authenticate and open the NewsAI editor's desk.", effect: 'hero' }}
          >
            Sign in
          </Button>
        </form>
      </motion.div>
    </div>
  )
}
