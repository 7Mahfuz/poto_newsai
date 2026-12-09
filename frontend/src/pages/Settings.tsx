import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Check, History, RotateCcw, X } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { ApifyTokensCard } from '../components/ApifyTokensCard'
import { AppearanceCard } from '../components/AppearanceCard'
import { FreeSourcesCard } from '../components/FreeSources'
import { Tip } from '../components/Tooltip'
import { Button, Card, Eyebrow, PageHeader, Skeleton, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { ago } from '../lib/format'

const PROMPT_INFO: Record<string, { title: string; desc: string }> = {
  facts: { title: 'Fact extraction', desc: 'Turns each source article into a fact sheet. Runs once per article.' },
  writer: { title: 'Article writer', desc: 'Writes the original story from fact sheets only, never from source text.' },
  rewrite: { title: 'Originality rewrite', desc: 'Used when a draft shares too much wording with a source.' },
  factcheck: { title: 'Fact check', desc: 'Lists claims in the draft that no fact sheet supports.' },
  transcript_facts: { title: 'Transcript facts', desc: 'Turns each part of a meeting or program transcript into a fact sheet with speakers and quotes.' },
  transcript_writer: { title: 'Transcript writer', desc: 'Writes the story on the From transcript page, from the transcript fact sheets only.' },
  transcript_polish: { title: 'Transcript polish', desc: 'Cleans up a recorded transcript on the Record & transcribe page: punctuation, filler words, paragraphs. Keeps every statement.' },
  transcript_revise: { title: 'Transcript edits', desc: 'Makes the change an editor asks for in their own words on the Record & transcribe page.' },
  desk_tags: { title: 'Daily desk filing', desc: 'Files each automatic Daily desk draft under potomac24.com categories, picks News, Events or Funding, and describes the AI picture.' },
  image_keywords: { title: 'Image search', desc: 'Suggests stock-photo searches for the story.' },
  opportunity_extract: { title: 'Funding & pitch reader', desc: 'Reads a page or news item and fills in a funding program or pitch competition: amount, deadline, who can apply, apply link. Never guesses.' },
  opportunity_writer: { title: 'Funding & pitch story writer', desc: 'Writes a story (or a roundup) from Live cards on the Funding and Pitch competitions pages, using only the card details.' },
  event_extract: { title: 'Event reader', desc: 'Reads an event page or news item and fills in an upcoming event: day, time, place, cost, registration link. Never guesses.' },
  event_filter: { title: 'Event screener', desc: 'On the Events page, keeps only listed events (Meetup, Eventbrite, calendars) that matter to Potomac24 readers and drops the rest.' },
  event_writer: { title: 'Event story writer', desc: 'Writes a story (or an events roundup) from Live cards on the Events page, using only the card details.' },
  headlines: { title: 'Headline ideas', desc: 'Suggests five alternative headlines on the Review page.' },
  polish: { title: 'Quick edits', desc: 'Shortens, lengthens, simplifies or formalizes a draft on the Review page, keeping every fact.' },
  scoop_writer: { title: 'Scoop Radar writer', desc: 'Writes a news brief from an SEC funding filing or a federal award on the Scoop Radar page: "raised" only for money already sold, attributed to the record, no guessed investors.' },
  social_pack: { title: 'Social pack', desc: 'Turns an article into a LinkedIn post, an X thread, a newsletter blurb and Instagram slides, using only what the article says.' },
  graph_extract: { title: 'Ecosystem Map reader', desc: 'Reads one story and lists the companies, people, investors and programs in it, and the connections the story states.' },
  ecosystem_ask: { title: 'Ask the ecosystem', desc: 'Answers questions on the Ecosystem Map page from stories, filings, awards and listings it finds, citing each one.' },
  live_moments: { title: 'Live moments', desc: 'On the Live Event Desk, flags announcements, numbers, quotes, decisions and claims to check in each new minute of the transcript.' },
  update_writer: { title: 'Story update writer', desc: 'Writes the updated version of a published story when new articles about it arrive.' },
}

export function Settings() {
  const prompts = useQuery({ queryKey: ['prompts'], queryFn: api.prompts })
  const config = useQuery({ queryKey: ['config'], queryFn: api.config })
  const [selected, setSelected] = useState('writer')
  const current = prompts.data?.find((p) => p.key === selected)

  return (
    <div>
      <PageHeader eyebrow="Settings" title="Prompts & pipeline">
        Every prompt edit is saved as a new version, and each draft records the version that wrote it.
      </PageHeader>
      <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
        <Card className="overflow-hidden">
          <div className="flex gap-1 overflow-x-auto border-b border-line-soft p-2">
            {Object.entries(PROMPT_INFO).map(([k, v]) => (
              <Tip key={k} tip={{ title: v.title, description: v.desc }}>
                <button
                  onClick={() => setSelected(k)}
                  className={clsx('rounded-lg px-3 py-1.5 text-sm whitespace-nowrap', selected === k ? 'bg-panel-2 text-ink' : 'text-muted hover:text-ink')}
                >
                  {v.title}
                </button>
              </Tip>
            ))}
          </div>
          {current ? <PromptEditor key={current.key + current.version} promptKey={current.key} version={current.version} system={current.system} /> : <Skeleton className="m-5 h-80" />}
        </Card>

        <div className="space-y-4">
          <FreeSourcesCard />
          <AppearanceCard />
          <Card className="p-5">
            <Eyebrow>Connections</Eyebrow>
            <ul className="mt-3 space-y-2.5 text-sm">
              {config.data &&
                Object.entries({
                  gemini_web: `Gemini web API (first choice) · ${config.data.models.gemini_web ?? 'gemini'}`,
                  gemini: `Gemini · ${keysLabel(config.data.key_counts.gemini)} · ${config.data.models.gemini}`,
                  groq: `Groq · ${keysLabel(config.data.key_counts.groq)} · ${config.data.models.groq_smart}`,
                  pexels: 'Pexels images',
                  unsplash: 'Unsplash images',
                  ai_image_edit: `AI pictures & remake · ${accountsLabel(config.data.key_counts.cloudflare ?? 0)} (Cloudflare)`,
                  apify: `LinkedIn & Facebook posts · ${tokensLabel(config.data.key_counts.apify ?? 0)} (Apify)`,
                  youtube: 'YouTube channels (YOUTUBE_API_KEY)',
                  newsletter: 'Newsletter inbox (NEWSLETTER_IMAP_*)',
                  wikimedia: 'Wikimedia Commons (BOT_CONTACT)',
                  github_actions: 'GitHub Actions "Run now"',
                }).map(([k, label]) => (
                  <li key={k} className="flex items-center justify-between gap-3">
                    <span className="truncate text-muted">{label}</span>
                    {config.data.keys[k] ? (
                      <span className="flex items-center gap-1 font-mono text-[0.6875rem] text-success"><Check className="size-3.5" /> connected</span>
                    ) : (
                      <span className="flex items-center gap-1 font-mono text-[0.6875rem] text-faint"><X className="size-3.5" /> not set</span>
                    )}
                  </li>
                ))}
            </ul>
            <p className="mt-4 text-xs text-faint">
              Keys are read from the server's <code className="font-mono">.env</code> file and never shown here. Add several,
              comma-separated, in <code className="font-mono">GEMINI_API_KEYS</code> / <code className="font-mono">GROQ_API_KEYS</code>, and
              Cloudflare accounts as <code className="font-mono">account_id:token</code> pairs in <code className="font-mono">CLOUDFLARE_ACCOUNTS</code>. The web API
              uses <code className="font-mono">GEMINI_WEB_URL</code> / <code className="font-mono">GEMINI_WEB_KEY</code>; restart the API after changing its key.
            </p>
          </Card>
          {config.data && <ApifyTokensCard count={config.data.key_counts.apify ?? 0} />}
          {config.data && Object.values(config.data.key_usage).some((k) => k.length > 0) && (
            <Card className="p-5">
              <Eyebrow>Key rotation</Eyebrow>
              <p className="mt-1 text-xs text-faint">Since the API started. A key that hits a rate limit rests, and the next one takes over.</p>
              {Object.entries(config.data.key_usage).filter(([, keys]) => keys.length).map(([provider, keys]) => (
                <div key={provider} className="mt-4">
                  <p className="text-sm">{PROVIDER_NAME[provider] ?? provider}</p>
                  <ul className="mt-1.5 space-y-1 font-mono text-[0.6875rem]">
                    {keys.map((k) => (
                      <li key={k.key} className="flex items-center gap-3 text-muted">
                        <span className={clsx('size-1.5 rounded-full', k.cooling_down_s > 0 ? 'bg-accent' : 'bg-success')} />
                        <span className="w-12 text-ink">{k.key}</span>
                        <span className="flex-1">{k.calls} calls</span>
                        <span className={k.rate_limited ? 'text-accent' : 'text-faint'}>
                          {k.cooling_down_s > 0 ? `resting ${k.cooling_down_s}s` : `${k.rate_limited} limits hit`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </Card>
          )}
          <Card className="p-5">
            <Eyebrow>Pipeline tuning</Eyebrow>
            <dl className="mt-3 space-y-2 text-sm">
              {config.data &&
                Object.entries(config.data.pipeline).map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3">
                    <dt className="text-muted">{k.replaceAll('_', ' ')}</dt>
                    <dd className="font-mono text-ink">{v}</dd>
                  </div>
                ))}
            </dl>
            <p className="mt-4 text-xs text-faint">Change these with environment variables, e.g. <code className="font-mono">MAX_CLUSTERS_PER_RUN</code>.</p>
          </Card>
        </div>
      </div>
    </div>
  )
}

const PROVIDER_NAME: Record<string, string> = { gemini_web: 'Gemini web API', gemini: 'Gemini', groq: 'Groq', cloudflare: 'Cloudflare accounts (AI image remake)' }

function accountsLabel(n: number) {
  return n === 0 ? 'no accounts' : n === 1 ? '1 account' : `${n} accounts`
}

function tokensLabel(n: number) {
  return n === 1 ? '1 token' : `${n} tokens`
}

function keysLabel(n: number) {
  return n === 0 ? 'no keys' : n === 1 ? '1 key' : `${n} keys`
}

function PromptEditor({ promptKey, version, system }: { promptKey: string; version: number; system: string }) {
  const qc = useQueryClient()
  const [text, setText] = useState(system)
  const [showHistory, setShowHistory] = useState(false)
  const history = useQuery({ queryKey: ['prompt-history', promptKey], queryFn: () => api.promptHistory(promptKey), enabled: showHistory })
  const done = (label: string) => () => {
    toast.success(label)
    qc.invalidateQueries({ queryKey: ['prompts'] })
    qc.invalidateQueries({ queryKey: ['prompt-history', promptKey] })
  }
  const save = useMutation({ mutationFn: () => api.savePrompt(promptKey, text), onSuccess: done('Prompt saved as a new version'), onError: (e: Error) => toast.error("Prompt wasn't saved", { description: e.message }) })
  const reset = useMutation({ mutationFn: () => api.resetPrompt(promptKey), onSuccess: done('Prompt reset to default'), onError: (e: Error) => toast.error("Prompt wasn't reset", { description: e.message }) })
  const confirm = useConfirm()
  const askReset = async () => {
    const ok = await confirm({
      title: 'Reset this prompt to the default?',
      body: <p>The default text is saved as version {version + 1}. Your current version stays in History, so you can copy it back later.{text !== system && ' Unsaved edits in the editor will be lost.'}</p>,
      confirmLabel: 'Reset to default',
    })
    if (ok) reset.mutate()
  }

  return (
    <div className="p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm text-muted">{PROMPT_INFO[promptKey]?.desc}</p>
          <p className="mt-0.5 font-mono text-[0.6875rem] text-faint">version {version}</p>
        </div>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="ghost"
            icon={<History className="size-3.5" />}
            tip={{ title: showHistory ? 'Hide prompt history' : 'Prompt history', description: 'Inspect and restore earlier saved versions of this prompt.' }}
            onClick={() => setShowHistory(!showHistory)}
          >
            History
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon={<RotateCcw className="size-3.5" />}
            loading={reset.isPending}
            tip={{ title: 'Reset to default', description: 'Restore the built-in default prompt as a new version (previous versions remain in history).' }}
            onClick={askReset}
          >
            Reset
          </Button>
          <Button
            size="sm"
            variant="primary"
            disabled={text === system || text.length < 20}
            loading={save.isPending}
            tip={{ title: `Save as v${version + 1}`, description: 'Save your edited prompt as the active version for future AI runs.' }}
            disabledReason={text === system ? 'Edit the prompt text before saving.' : text.length < 20 ? 'Prompt text must be at least 20 characters.' : undefined}
            onClick={() => save.mutate()}
          >
            Save as v{version + 1}
          </Button>
        </div>
      </div>
      <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={20} className="mt-4 font-mono text-[0.78125rem] leading-relaxed" spellCheck={false} aria-label="Prompt text" />
      {showHistory && (
        <ul className="mt-4 divide-y divide-line-soft rounded-xl border border-line-soft">
          {history.data?.map((p) => (
            <li key={p.version} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
              <span className="font-mono text-xs">v{p.version}</span>
              <span className="flex-1 truncate text-xs text-faint">{p.system.slice(0, 100)}</span>
              <span className="text-xs text-faint">{ago(p.created_at)}</span>
              <Button
                size="sm"
                variant="ghost"
                tip={{ title: `Load v${p.version}`, description: 'Copy this version into the editor so you can review or save it.' }}
                onClick={() => setText(p.system)}
              >
                Load
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
