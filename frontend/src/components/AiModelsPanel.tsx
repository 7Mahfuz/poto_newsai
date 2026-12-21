import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { FlaskConical } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import type { AiGatewayModels, AiModelTiers, AiTier } from '../lib/types'
import { ProviderOrder, type OrderItem } from './ProviderOrder'
import { Button } from './ui'

// Same rule as the server: letters, numbers and . _ : / @ + - (e.g. "meta/muse-ember-1.1:free").
const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,119}$/

/**
 * Settings, under the AI order: the models tried inside each free gateway (FreeModel, NaraRouter, TokenHarbor,
 * OpenRouter) for one kind of task. Reorder, switch off, add a model name to try, or test one model on its own.
 */
export function AiModelsPanel({ tier }: { tier: AiTier['key'] }) {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const list = useQuery({ queryKey: ['ai-models'], queryFn: api.aiModels })
  const providers = list.data?.tiers.find((t) => t.key === tier)?.providers ?? []
  const [pick, setPick] = useState<string>('freemodel')
  const gw = providers.find((p) => p.key === pick) ?? providers[0]
  const [testing, setTesting] = useState<string | null>(null)

  const saved = (data: AiModelTiers) => qc.setQueryData(['ai-models'], data)
  const save = useMutation({
    mutationFn: ({ gw, items }: { gw: AiGatewayModels; items: OrderItem[] }) =>
      api.saveAiModels(tier, gw.key, items.map((i) => i.key), items.filter((i) => !i.on).map((i) => i.key)),
    onSuccess: (data, { gw }) => {
      saved(data)
      toast.success(`${gw.name}: model order saved`, { description: 'It applies at once, also to jobs already waiting.' })
    },
    onError: (e: Error) => toast.error("The model order wasn't saved", { description: e.message }),
  })
  const reset = useMutation({
    mutationFn: (gw: AiGatewayModels) => api.resetAiModels(tier, gw.key),
    onSuccess: (data, gw) => {
      saved(data)
      toast.success(`${gw.name}: back to the models from .env`)
    },
    onError: (e: Error) => toast.error("The models weren't reset", { description: e.message }),
  })

  const askReset = async (gw: AiGatewayModels) => {
    const ok = await confirm({
      title: `Go back to ${gw.name}'s models from .env?`,
      body: <p>Your order and switches for these models are forgotten, and models you added are removed.</p>,
      confirmLabel: 'Use .env models',
    })
    if (ok) reset.mutate(gw)
  }

  const test = async (gw: AiGatewayModels, model: string) => {
    setTesting(model)
    try {
      const r = await api.testAiModel(gw.key, model)
      if (r.ok) toast.success(`${model} works`, { description: `Answered in ${r.seconds} s: "${r.answer}"` })
      else toast.error(`${model} didn't answer`, { description: r.error, duration: 12000 })
    } catch (e) {
      toast.error("The test couldn't run", { description: (e as Error).message })
    } finally {
      setTesting(null)
    }
  }

  if (list.isError) return <p className="mt-3 text-xs text-danger">Couldn't load the models: {(list.error as Error).message}</p>
  if (!gw) return null

  const items: OrderItem[] = gw.models.map((m) => ({
    key: m.id,
    name: m.id,
    on: m.on,
    ready: true,
    removable: m.added,
    note: m.added ? 'Added by you' : undefined,
  }))

  return (
    <div className="mt-5 border-t border-line-soft pt-4">
      <div className="text-[0.8125rem] font-medium text-ink">Models inside each provider</div>
      <p className="mt-0.5 text-xs text-faint">
        These providers try several models in turn, on the same key. When one is busy or fails, the next model is tried. Test asks
        one model a tiny question (uses one request of the free quota).
      </p>
      <div className="mt-2 flex flex-wrap gap-1" role="tablist" aria-label="Provider">
        {providers.map((p) => (
          <button
            key={p.key}
            type="button"
            role="tab"
            aria-selected={p.key === gw.key}
            onClick={() => setPick(p.key)}
            className={clsx(
              'rounded-md border px-2 py-1 text-xs transition-colors',
              p.key === gw.key ? 'border-accent/50 bg-accent/10 text-ink' : 'border-line text-muted hover:text-ink',
            )}
          >
            {p.name.replace(' free models', '')}
            {p.customized && <span className="ml-1 text-accent" title="Your own model order">•</span>}
          </button>
        ))}
      </div>
      {!gw.ready && <p className="mt-2 text-xs text-muted">No {gw.name} key is set on the server, so these models aren't used yet.</p>}
      <div className="mt-2">
        <ProviderOrder
          // Remount when the saved list or the provider changes, so the editor starts from what is saved.
          key={tier + gw.key + gw.models.map((m) => `${m.id}${m.on ? 1 : 0}`).join(',')}
          items={items}
          customized={gw.customized}
          saving={save.isPending}
          resetting={reset.isPending}
          noun="model"
          onSave={(draft) => save.mutate({ gw, items: draft })}
          onReset={() => void askReset(gw)}
          resetLabel=".env models"
          resetTip="Forget your order and switches, and remove added models. The models from .env are used again."
          add={{
            placeholder: 'Model name, e.g. glm-5.3-flash-free',
            label: `Add a ${gw.name} model`,
            check: (name) => (MODEL_NAME.test(name) ? null : 'Use letters, numbers and . _ : / @ + - only, no spaces.'),
          }}
          rowExtra={(item) => (
            <Button
              size="sm"
              variant="ghost"
              className="!size-8 shrink-0 !px-0"
              icon={<FlaskConical className="size-4 shrink-0" />}
              aria-label={`Test ${item.name}`}
              loading={testing === item.key}
              disabled={!gw.ready || (testing !== null && testing !== item.key)}
              disabledReason={!gw.ready ? `No ${gw.name} key is set on the server.` : 'Another test is running.'}
              tip={{ title: 'Test this model', description: 'Ask it a tiny question now. Free models can take a minute.' }}
              onClick={() => void test(gw, item.key)}
            />
          )}
        />
      </div>
    </div>
  )
}
