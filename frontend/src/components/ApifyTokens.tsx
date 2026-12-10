/**
 * Settings > Connections > Apify: asks Apify about each token in APIFY_TOKEN (comma-separated) and shows which work,
 * which were refused (expired or revoked), which have no credit left this month, and how much each has used.
 */
import { useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { RefreshCw } from 'lucide-react'
import { api } from '../lib/api'
import type { ApifyToken } from '../lib/types'
import { Button, Skeleton } from './ui'

const STATE: Record<ApifyToken['state'], { label: string; dot: string; text: string }> = {
  working: { label: 'working', dot: 'bg-success', text: 'text-success' },
  used_up: { label: 'credit used up', dot: 'bg-accent', text: 'text-accent' },
  refused: { label: 'expired or revoked', dot: 'bg-danger', text: 'text-danger' },
  unreachable: { label: 'not checked', dot: 'bg-faint', text: 'text-faint' },
}

const money = (n: number | null) => (n === null ? '–' : `$${n.toFixed(2)}`)
const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : null)

/** The Apify token check, shared by the Connections row (its status) and its open panel (each token). */
export function useApifyTokens(count: number) {
  return useQuery({ queryKey: ['apify-tokens'], queryFn: api.apifyTokens, enabled: count > 0, staleTime: 60_000 })
}

export function ApifyTokensPanel({ count }: { count: number }) {
  const q = useApifyTokens(count)
  const sm = q.data?.summary
  const counts = sm
    ? [
        sm.working ? `${sm.working} working` : null,
        sm.used_up ? `${sm.used_up} used up` : null,
        sm.refused ? `${sm.refused} expired` : null,
        sm.unreachable ? `${sm.unreachable} not checked` : null,
      ].filter(Boolean)
    : []
  return (
    <div>
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-faint">Checked with Apify when this page opened.</p>
        <Button
          size="sm"
          variant="ghost"
          aria-label="Check again"
          loading={q.isFetching}
          icon={<RefreshCw className="size-3.5" />}
          onClick={() => q.refetch()}
          tip={{ title: 'Check again', description: 'Ask Apify about every token now.' }}
        />
      </div>
      {q.isLoading ? (
        <Skeleton className="mt-2 h-16" />
      ) : q.isError ? (
        <p className="mt-2 text-sm text-danger">Couldn’t check the tokens: {(q.error as Error).message}</p>
      ) : (
        sm && (
          <>
            <p className="mt-1 text-sm">
              {counts.join(' · ')}
              {sm.left_usd !== null && <span className="text-muted"> · {money(sm.left_usd)} left this month</span>}
            </p>
            <ul className="mt-2 space-y-2 font-mono text-[0.6875rem]">
              {q.data!.tokens.map((t) => {
                const st = STATE[t.state]
                return (
                  <li key={t.key} className="text-muted">
                    <div className="flex items-center gap-3">
                      <span className={clsx('size-1.5 shrink-0 rounded-full', st.dot)} />
                      <span className="w-16 shrink-0 text-ink">{t.key}</span>
                      <span className="min-w-0 flex-1 truncate">{t.username ?? ''}</span>
                      <span className={st.text}>{st.label}</span>
                    </div>
                    {(t.used_usd !== null || t.message) && (
                      <p className="ml-[1.125rem] mt-0.5 text-faint">
                        {t.used_usd !== null && `${money(t.used_usd)} of ${money(t.limit_usd)} used${day(t.resets_at) ? `, resets ${day(t.resets_at)}` : ''}`}
                        {t.used_usd !== null && t.message ? ' · ' : ''}
                        {t.state !== 'working' && t.message}
                      </p>
                    )}
                  </li>
                )
              })}
            </ul>
          </>
        )
      )}
      <p className="mt-3 text-xs text-faint">
        Add several in <code className="font-mono">APIFY_TOKEN</code>, comma-separated. Each press uses the token with the most credit left and moves
        on when one is refused or runs out. The tokens themselves are never shown.
      </p>
    </div>
  )
}
