/**
 * Settings > Connections: one short row per provider with its health at a glance. Click a row to see its keys or
 * tokens (masked), how each is doing, and where to set them.
 */
import { clsx } from 'clsx'
import { ChevronDown } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import type { AppConfig, KeyUsage } from '../lib/types'
import { ApifyTokensPanel, useApifyTokens } from './ApifyTokens'
import { Card, BlockHeading } from './ui'

type Tone = 'ok' | 'warn' | 'bad' | 'off'
const TONE: Record<Tone, { dot: string; text: string }> = {
  ok: { dot: 'bg-success', text: 'text-success' },
  warn: { dot: 'bg-warning', text: 'text-warning' },
  bad: { dot: 'bg-danger', text: 'text-danger' },
  off: { dot: 'bg-faint', text: 'text-faint' },
}

interface Provider {
  id: string
  name: string
  /** Key in config.keys saying whether it's set up. */
  key: string
  /** Key in config.key_usage with per-key rotation stats. */
  usage?: string
  model?: string
  count?: { n: number; unit: 'key' | 'account' | 'token' }
  /** Where to set it in the server's .env. */
  env: ReactNode
}

const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'}`
const code = (s: string) => <code className="font-mono">{s}</code>

function providers(c: AppConfig): Provider[] {
  return [
    { id: 'gemini_web', name: 'Gemini web API', key: 'gemini_web', usage: 'gemini_web', model: c.models.gemini_web ?? 'gemini',
      env: <>Last resort for every task (often slow). Set {code('GEMINI_WEB_URL')} and {code('GEMINI_WEB_KEY')}; restart the API after changing the key.</> },
    { id: 'gemini', name: 'Gemini', key: 'gemini', usage: 'gemini', model: c.models.gemini, count: { n: c.key_counts.gemini, unit: 'key' },
      env: <>Add several, comma-separated, in {code('GEMINI_API_KEYS')}. A key that hits a rate limit rests and the next takes over.</> },
    { id: 'groq', name: 'Groq', key: 'groq', usage: 'groq', model: c.models.groq_smart, count: { n: c.key_counts.groq, unit: 'key' },
      env: <>Add several, comma-separated, in {code('GROQ_API_KEYS')}.</> },
    { id: 'freemodel', name: 'FreeModel (fallback)', key: 'freemodel', usage: 'freemodel', model: c.models.freemodel, count: { n: c.key_counts.freemodel ?? 0, unit: 'key' },
      env: <>Tried after Gemini and Groq. Add keys, comma-separated, in {code('FREEMODEL_API_KEYS')}. Free plan: 1M tokens a month, 30 requests a minute.</> },
    { id: 'bynara', name: 'NaraRouter free models (fallback)', key: 'bynara', usage: 'bynara', model: c.models.bynara, count: { n: c.key_counts.bynara ?? 0, unit: 'key' },
      env: <>Tried after FreeModel. Add keys, comma-separated, in {code('BYNARA_API_KEYS')}. Only its free models work without credit (daily allowance).</> },
    { id: 'tokenharbor', name: 'TokenHarbor free models (fallback)', key: 'tokenharbor', usage: 'tokenharbor', model: c.models.tokenharbor, count: { n: c.key_counts.tokenharbor ?? 0, unit: 'key' },
      env: <>Tried after NaraRouter. Add keys, comma-separated, in {code('TOKENHARBOR_API_KEYS')}. Only its {code(':free')} models work without balance (weekly allowance).</> },
    { id: 'openrouter', name: 'OpenRouter free models (fallback)', key: 'openrouter', usage: 'openrouter', model: c.models.openrouter, count: { n: c.key_counts.openrouter ?? 0, unit: 'key' },
      env: <>Tried after TokenHarbor. Add keys, comma-separated, in {code('OPENROUTER_API_KEYS')}. Free: 50 requests a day per account.</> },
    { id: 'cloudflare', name: 'AI pictures & remake (Cloudflare)', key: 'ai_image_edit', usage: 'cloudflare', count: { n: c.key_counts.cloudflare ?? 0, unit: 'account' },
      env: <>Add accounts as {code('account_id:token')} pairs, comma-separated, in {code('CLOUDFLARE_ACCOUNTS')}.</> },
    { id: 'apify', name: 'LinkedIn & Facebook posts (Apify)', key: 'apify', count: { n: c.key_counts.apify ?? 0, unit: 'token' },
      env: null },
    { id: 'pexels', name: 'Pexels images', key: 'pexels', env: <>Set {code('PEXELS_API_KEY')}.</> },
    { id: 'unsplash', name: 'Unsplash images', key: 'unsplash', env: <>Set {code('UNSPLASH_ACCESS_KEY')}.</> },
    { id: 'youtube', name: 'YouTube channels', key: 'youtube', env: <>Set {code('YOUTUBE_API_KEY')}.</> },
    { id: 'newsletter', name: 'Newsletter inbox', key: 'newsletter', env: <>Set the {code('NEWSLETTER_IMAP_*')} variables.</> },
    { id: 'email', name: 'Emails to users (Resend)', key: 'email', env: <>Sends invites and “Forgot password” links. Set {code('RESEND_API_KEY')} and {code('EMAIL_FROM')}; the sender's domain must be verified in Resend.</> },
    { id: 'openverse', name: 'Openverse images & Congress portraits', key: 'openverse', env: null },
    { id: 'wikimedia', name: 'Wikimedia Commons & Wikidata portraits', key: 'wikimedia', env: <>Set {code('BOT_CONTACT')} to an email or web address: Wikimedia refuses apps that give no contact.</> },
    { id: 'github_actions', name: 'GitHub Actions "Run now"', key: 'github_actions', env: <>Set {code('GITHUB_TOKEN')} and {code('GITHUB_REPO')} (owner/repo).</> },
  ]
}

/** Health of keys we rotate through: all fine, some resting after a rate limit, or all resting. */
function usageHealth(keys: KeyUsage[]): { tone: Tone; label: string } | null {
  if (!keys.length) return null
  const resting = keys.filter((k) => k.cooling_down_s > 0).length
  if (resting === 0) return { tone: 'ok', label: 'healthy' }
  if (resting === keys.length) return { tone: 'bad', label: 'all resting' }
  return { tone: 'warn', label: `${resting} resting` }
}

export function ConnectionsCard({ config }: { config: AppConfig }) {
  const [open, setOpen] = useState<string | null>(null)
  const apify = useApifyTokens(config.key_counts.apify ?? 0)

  const statusOf = (p: Provider): { tone: Tone; label: string } => {
    if (!config.keys[p.key]) return { tone: 'off', label: 'not set' }
    if (p.id === 'apify') {
      const sm = apify.data?.summary
      if (apify.isLoading) return { tone: 'off', label: 'checking…' }
      if (apify.isError || !sm) return { tone: 'warn', label: "couldn't check" }
      if (sm.working === 0) return { tone: 'bad', label: 'none working' }
      return sm.working < apify.data!.tokens.length ? { tone: 'warn', label: `${sm.working} of ${apify.data!.tokens.length} working` } : { tone: 'ok', label: 'healthy' }
    }
    return (p.usage && usageHealth(config.key_usage[p.usage] ?? [])) || { tone: 'ok', label: 'connected' }
  }

  return (
    <Card className="p-5">
      <BlockHeading>Connections</BlockHeading>
      <p className="mt-1 text-xs text-faint">Click a provider to see its keys and their health.</p>
      <ul className="mt-3 divide-y divide-line-soft">
        {providers(config).map((p) => {
          const st = statusOf(p)
          const isOpen = open === p.id
          const keys = p.usage ? config.key_usage[p.usage] ?? [] : []
          return (
            <li key={p.id}>
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => setOpen(isOpen ? null : p.id)}
                className="flex w-full items-center gap-3 py-2.5 text-left text-sm hover:text-ink"
              >
                <span className={clsx('size-2 shrink-0 rounded-full', TONE[st.tone].dot)} />
                <span className="min-w-0 flex-1 truncate text-muted">{p.name}</span>
                {p.count && p.count.n > 0 && <span className="font-condensed text-xs text-faint">{plural(p.count.n, p.count.unit)}</span>}
                <span className={clsx('font-condensed text-xs', TONE[st.tone].text)}>{st.label}</span>
                <ChevronDown className={clsx('size-3.5 shrink-0 text-faint transition-transform', isOpen && 'rotate-180')} />
              </button>
              {isOpen && (
                <div className="space-y-2 pb-3 pl-5 text-xs">
                  {p.model && (
                    <p className="text-muted">
                      Model <span className="font-mono text-ink">{p.model}</span>
                    </p>
                  )}
                  {p.id === 'apify' ? (
                    config.keys.apify ? <ApifyTokensPanel count={config.key_counts.apify ?? 0} /> : <p className="text-faint">Set {code('APIFY_TOKEN')} (several allowed, comma-separated).</p>
                  ) : (
                    <>
                      {keys.length > 0 ? (
                        <ul className="space-y-1 font-condensed text-xs">
                          {keys.map((k) => (
                            <li key={k.key} className="flex items-center gap-3 text-muted">
                              <span className={clsx('size-1.5 rounded-full', k.cooling_down_s > 0 ? 'bg-warning' : 'bg-success')} />
                              <span className="w-12 text-ink">{k.key}</span>
                              <span className="flex-1">{k.calls} calls</span>
                              <span className={k.rate_limited ? 'text-warning' : 'text-faint'}>
                                {k.cooling_down_s > 0 ? `resting ${k.cooling_down_s}s` : `${k.rate_limited} limits hit`}
                              </span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        config.keys[p.key] && p.usage && <p className="text-faint">No calls since the API started, so no per-key health yet.</p>
                      )}
                      {p.env && <p className="text-faint">{p.env}</p>}
                    </>
                  )}
                </div>
              )}
            </li>
          )
        })}
      </ul>
      <p className="mt-3 text-xs text-faint">
        Keys are read from the server's {code('.env')} file and only their masked ends are shown. Call counts are since the API started.
      </p>
    </Card>
  )
}
