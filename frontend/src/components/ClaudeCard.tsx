import { useMutation, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Sparkles } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { Button, Card, BlockHeading, Input, Select, Toggle } from './ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { money, useClaudeStatus } from '../lib/claude'
import { ago } from '../lib/format'
import type { ClaudeStatus } from '../lib/types'

// A feature's own model / effort picker: small, side by side.
const COMPACT =
  'h-7 rounded-md border border-line bg-panel px-1.5 text-xs text-muted transition-colors hover:text-ink focus:border-accent/60 focus:outline-none disabled:opacity-60'

// The jobs behind every news draft. Automatic news never uses Claude (backend: claude.free_ai_only).
const NEWS_JOBS = new Set(['write', 'facts', 'factcheck', 'desk'])

/** Settings: Claude (paid): set up or not, the model, this month's estimated spend against the monthly limit (by
 *  feature), the latest calls, and a test. The key lives in .env; it is never shown. */
export function ClaudeCard() {
  const qc = useQueryClient()
  const status = useClaudeStatus()
  const saved = (data: ClaudeStatus) => qc.setQueryData(['claude'], data)
  const s = status.data
  const [limit, setLimit] = useState<string | null>(null)
  const limitText = limit ?? (s ? String(s.limit) : '')
  const limitValue = Number(limitText)
  const limitProblem =
    limitText.trim() === '' ? 'Enter a dollar amount.' : !Number.isFinite(limitValue) || limitValue < 0 || limitValue > 1000 ? 'Use an amount from $0 to $1,000.' : null

  const confirm = useConfirm()
  const flip = async (f: ClaudeStatus['features'][number], on: boolean) => {
    if (on && f.group === 'ai') {
      const ok = await confirm({
        title: `Use Claude for ${f.label.toLowerCase()}?`,
        body: (
          <div className="space-y-2">
            <p>{f.hint}</p>
            <p>
              Claude does this job first and is charged for each use; if it fails or this month's limit ({money(s?.limit ?? 0)}) is used up, the free AI does it as
              before.
              {NEWS_JOBS.has(f.key) ? ' It is used for news you fetch and drafts you ask for. Automatic news always uses the free AI.' : ''}
              {f.key === 'live' ? ' It runs every minute or two while an event is being recorded.' : ''}
            </p>
          </div>
        ),
        confirmLabel: 'Use Claude',
      })
      if (!ok) return
    }
    save.mutate({ features: { [f.key]: on } })
  }
  const save = useMutation({
    mutationFn: api.saveClaude,
    onSuccess: (data, body) => {
      saved(data)
      if (body.features) {
        const [key, on] = Object.entries(body.features)[0] ?? []
        const label = data.features.find((f) => f.key === key)?.label ?? 'That feature'
        const group = data.features.find((f) => f.key === key)?.group
        toast.success(`${label} with Claude switched ${on ? 'on' : 'off'}`, {
          description:
            group === 'ai'
              ? on
                ? 'Claude does this job first from now on; the free AI steps in when Claude can’t.'
                : 'The free AI does this job again. Nothing is charged for it.'
              : on
                ? 'Its button works again.'
                : 'Its button stays greyed out until you switch it back on. Nothing is charged for it.',
        })
        return
      }
      const modelName = (id: string | null | undefined) => data.models.find((m) => m.id === id)?.name ?? id
      const effortName = (id: string | null | undefined) => data.efforts.find((e) => e.id === id)?.name ?? 'Automatic'
      if (body.feature_prefs) {
        const [key, choice] = Object.entries(body.feature_prefs)[0] ?? []
        const f = data.features.find((x) => x.key === key)
        const what =
          choice && 'model' in choice
            ? `model: ${choice.model ? modelName(choice.model) : 'the default'}`
            : `effort: ${choice?.effort ? effortName(choice.effort) : 'the default'}`
        toast.success(`${f?.label ?? 'That feature'} now uses ${what}`)
        return
      }
      if (body.effort) {
        toast.success(`Default effort: ${body.effort === 'auto' ? 'Automatic (each job’s own)' : effortName(body.effort)}`, {
          description: 'Features with their own effort keep it.',
        })
        return
      }
      setLimit(null)
      toast.success(body.model ? `Claude now uses ${modelName(data.model)} by default` : `Monthly limit set to ${money(data.limit)}`, {
        ...(body.model ? { description: 'Features with their own model keep it.' } : {}),
      })
    },
    onError: (e: Error) =>
      toast.error("Claude's settings weren't saved", {
        description: e.message,
      }),
  })
  const test = useMutation({
    mutationFn: api.claudeTest,
    onSuccess: (r) => {
      toast.success('Claude is connected', {
        description: `"${r.answer}" · cost ${money(r.cost)}`,
      })
      void qc.invalidateQueries({ queryKey: ['claude'] })
    },
    onError: (e: Error) => toast.error("Claude didn't answer", { description: e.message }),
  })

  const used = s ? Math.min(1, s.limit > 0 ? s.month_spent / s.limit : 1) : 0
  const model = s?.models.find((m) => m.id === s.model)

  return (
    <Card className="p-5">
      <BlockHeading>Claude (paid)</BlockHeading>
      <p className="mt-1 text-xs text-faint">
        Web research for a story, reading its photos and flyers, and writing and checking AI picture prompts (Review page). Everything else stays on the free AI. The key
        is set in <code className="font-mono">.env</code> (<code className="font-mono">ANTHROPIC_API_KEY</code>).
      </p>
      {status.isError && <p className="mt-3 text-xs text-danger">Couldn't load Claude's status: {(status.error as Error).message}</p>}
      {s && !s.configured && (
        <p className="mt-3 rounded-lg bg-panel-2 p-3 text-xs text-muted">
          Not set up. Add <code className="font-mono">ANTHROPIC_API_KEY=sk-ant-…</code> to the server's <code className="font-mono">.env</code> file and restart the API.
          The Claude buttons stay greyed out until then.
        </p>
      )}
      {s?.configured && (
        <div className="mt-3 space-y-4">
          <div>
            <div className="flex items-baseline justify-between gap-2 text-sm">
              <span className="text-muted">This month</span>
              <span className="font-condensed text-ink">
                {money(s.month_spent)} <span className="text-faint">of {money(s.limit)}</span>
              </span>
            </div>
            <div
              className="mt-1.5 h-2 overflow-hidden rounded-full bg-panel-2"
              role="meter"
              aria-valuemin={0}
              aria-valuemax={s.limit}
              aria-valuenow={s.month_spent}
              aria-label="Claude spend this month"
            >
              <div
                className={clsx('h-full rounded-full', used >= 1 ? 'bg-danger' : used >= 0.8 ? 'bg-warning' : 'bg-success')}
                style={{
                  width: `${Math.max(used * 100, s.month_spent > 0 ? 2 : 0)}%`,
                }}
              />
            </div>
            <p className="mt-1 text-xs text-faint">
              Today {money(s.today_spent)}. Estimated from list prices (web search {money(s.search_price)} each); the Claude Console has the official bill.
            </p>
            {s.blocked && <p className="mt-2 text-xs text-danger">{s.blocked}</p>}
          </div>

          <div className="grid grid-cols-2 gap-2">
            <label className="block text-xs text-muted">
              Default model
              <Select
                value={s.model}
                onChange={(e) => save.mutate({ model: e.target.value })}
                disabled={save.isPending}
                aria-label="Default Claude model"
                className="mt-1"
                tip={{
                  title: 'Default model',
                  description:
                    'Used by every feature without its own model. Opus is the most careful with facts; Sonnet costs about half as much; Haiku is far cheaper but less careful.',
                }}
              >
                {s.models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </Select>
            </label>
            <label className="block text-xs text-muted">
              Default effort
              <Select
                value={s.effort}
                onChange={(e) => save.mutate({ effort: e.target.value })}
                disabled={save.isPending}
                aria-label="Default Claude effort"
                className="mt-1"
                tip={{
                  title: 'Default effort',
                  description:
                    'How hard Claude thinks before answering. More effort is more careful but slower and costs more. Automatic uses each job’s own: low for reading and sorting, medium for writing and research.',
                }}
              >
                <option value="auto">Automatic</option>
                {s.efforts.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.name}
                  </option>
                ))}
              </Select>
            </label>
          </div>
          <p className="-mt-2 text-xs text-faint">
            {model ? `${model.name}: ${model.note.toLowerCase()}. ` : ''}
            {s.effort === 'auto'
              ? 'Automatic effort: low for reading and sorting, medium for writing and research.'
              : s.efforts.find((e) => e.id === s.effort)?.note + '.'}{' '}
            Each feature below can use its own.
          </p>
          {model && (
            <p className="-mt-2 text-xs text-faint">
              A web research costs about {model.id === 'claude-opus-5-5' ? '$0.25–0.50' : model.id === 'claude-sonnet-5-5' ? '$0.12–0.25' : '$0.03–0.06'}, reading
              pictures or writing a picture prompt about {model.id === 'claude-haiku-5-5' ? 'a tenth of a cent' : '1–2 cents'}.
            </p>
          )}

          {(['tools', 'ai'] as const).map((group) => (
            <div key={group}>
              <p className="text-xs text-muted">{group === 'tools' ? 'Claude buttons' : 'Jobs the free AI does: Claude first when on'}</p>
              <p className="text-xs text-faint">
                {group === 'tools'
                  ? 'Charged only when someone clicks them. Off: the button is greyed out.'
                  : `Off (to start with): the free AI does them, as before. On: Claude does them, and the free AI steps in if Claude fails or the limit is reached. Automatic news always uses the free AI. ${
                      s.features.filter((f) => f.group === 'ai' && f.on).length
                    } of ${s.features.filter((f) => f.group === 'ai').length} on.`}
              </p>
              <ul className="mt-2 space-y-2.5">
                {s.features
                  .filter((f) => f.group === group)
                  .map((f) => (
                    <li key={f.key}>
                      <div className="flex items-start justify-between gap-3">
                        <div className="min-w-0">
                          <p className="text-sm text-ink">{f.label}</p>
                          <p className="text-xs text-faint">{f.hint}</p>
                        </div>
                        <div className={clsx('pt-0.5', save.isPending && 'pointer-events-none opacity-60')}>
                          <Toggle
                            checked={f.on}
                            label={`${f.label} with Claude`}
                            onChange={(on) => void flip(f, on)}
                            tip={{
                              title: f.on ? 'Switch off' : 'Switch on',
                              description:
                                group === 'ai'
                                  ? f.on
                                    ? 'The free AI does this job again; nothing is charged for it.'
                                    : 'Claude does this job first (paid); the free AI steps in when Claude can’t.'
                                  : f.on
                                    ? 'Claude stops doing this; its button is greyed out and nothing is charged for it.'
                                    : 'Claude may do this again.',
                            }}
                          />
                        </div>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        <select
                          value={f.model ?? ''}
                          onChange={(e) =>
                            save.mutate({
                              feature_prefs: {
                                [f.key]: { model: e.target.value },
                              },
                            })
                          }
                          disabled={save.isPending}
                          aria-label={`${f.label}: model`}
                          className={COMPACT}
                        >
                          <option value="">Model: default</option>
                          {s.models.map((m) => (
                            <option key={m.id} value={m.id}>
                              Model: {m.name.replace('Claude ', '')}
                            </option>
                          ))}
                        </select>
                        <select
                          value={f.effort ?? ''}
                          onChange={(e) =>
                            save.mutate({
                              feature_prefs: {
                                [f.key]: { effort: e.target.value },
                              },
                            })
                          }
                          disabled={save.isPending}
                          aria-label={`${f.label}: effort`}
                          className={COMPACT}
                        >
                          <option value="">Effort: default</option>
                          {s.efforts.map((e) => (
                            <option key={e.id} value={e.id}>
                              Effort: {e.name.toLowerCase()}
                            </option>
                          ))}
                        </select>
                      </div>
                    </li>
                  ))}
              </ul>
            </div>
          ))}

          {s.by_feature.length > 0 && (
            <dl className="space-y-1 text-xs">
              {s.by_feature.map((f) => (
                <div key={f.feature} className="flex justify-between gap-3">
                  <dt className="text-muted">
                    {f.label}{' '}
                    <span className="text-faint">
                      · {f.calls} {f.calls === 1 ? 'call' : 'calls'}
                      {f.searches ? `, ${f.searches} searches` : ''}
                    </span>
                  </dt>
                  <dd className="font-condensed text-ink">{money(f.cost)}</dd>
                </div>
              ))}
            </dl>
          )}

          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault()
              if (!limitProblem) save.mutate({ monthly_limit: limitValue })
            }}
          >
            <label className="flex-1 text-xs text-muted">
              Monthly limit (US$)
              <Input
                type="number"
                inputMode="decimal"
                min={0}
                max={1000}
                step={1}
                value={limitText}
                onChange={(e) => setLimit(e.target.value)}
                aria-describedby="claude-limit-hint"
                className="mt-1 h-8"
              />
            </label>
            <Button
              type="submit"
              size="sm"
              variant="outline"
              loading={save.isPending && save.variables?.monthly_limit !== undefined}
              disabled={Boolean(limitProblem) || limitValue === s.limit || save.isPending}
              disabledReason={limitProblem ?? (limitValue === s.limit ? 'This is the limit already.' : undefined)}
            >
              Save
            </Button>
          </form>
          <p id="claude-limit-hint" className="-mt-2 text-xs text-faint">
            When this month's spend reaches it, Claude stops until next month and the app carries on with the free AI.
          </p>

          <Button
            size="sm"
            variant="outline"
            icon={<Sparkles className="size-3.5" />}
            loading={test.isPending}
            disabled={Boolean(s.blocked) || test.isPending}
            disabledReason={s.blocked ?? undefined}
            tip={{
              title: 'Test Claude',
              description: 'Asks Claude for a one-line answer (about $0.001) to show the key works.',
            }}
            onClick={() => test.mutate()}
          >
            Test Claude
          </Button>

          {s.recent.length > 0 && (
            <div className="border-t border-line-soft pt-3">
              <p className="text-xs text-muted">Latest calls</p>
              <ul className="mt-2 space-y-1.5">
                {s.recent.map((r, i) => (
                  <li key={i} className="flex items-baseline gap-2 text-xs">
                    <span className={clsx('size-1.5 shrink-0 translate-y-[-1px] rounded-full', r.ok ? 'bg-success' : 'bg-danger')} />
                    <span className="min-w-0 flex-1 truncate text-muted" title={r.note ?? undefined}>
                      {r.label}
                      {r.article_id ? (
                        <>
                          {' · '}
                          <Link className="underline decoration-line underline-offset-2 hover:text-ink" to={`/review/${r.article_id}`}>
                            draft #{r.article_id}
                          </Link>
                        </>
                      ) : null}
                      {r.note ? <span className="text-faint"> · {r.note}</span> : null}
                    </span>
                    <span className="shrink-0 text-faint">{r.at ? ago(r.at) : ''}</span>
                    <span className="shrink-0 font-condensed text-ink">{money(r.cost)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Card>
  )
}
