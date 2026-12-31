import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import type { AiTier } from '../lib/types'
import { AiModelsPanel } from './AiModelsPanel'
import { ProviderOrder, type OrderItem } from './ProviderOrder'
import { Card, BlockHeading } from './ui'

/** Settings: which AI provider is asked first, for writing & review and for reading articles. */
export function AiOrderCard() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const list = useQuery({ queryKey: ['ai-order'], queryFn: api.aiOrder })
  const [tabKey, setTabKey] = useState<AiTier['key']>('smart')
  const tiers = list.data?.tiers ?? []
  const tab = tiers.find((t) => t.key === tabKey)

  const saved = (data: { tiers: AiTier[] }) => qc.setQueryData(['ai-order'], data)
  const save = useMutation({
    mutationFn: ({ tier, items }: { tier: AiTier; items: OrderItem[] }) =>
      api.saveAiOrder(tier.key, items.map((i) => i.key), items.filter((i) => !i.on).map((i) => i.key)),
    onSuccess: (data, { tier }) => {
      saved(data)
      toast.success(`Order saved for ${tier.title.toLowerCase()}`, { description: 'It applies at once, also to jobs already waiting.' })
    },
    onError: (e: Error) => toast.error("The order wasn't saved", { description: e.message }),
  })
  const reset = useMutation({
    mutationFn: (tier: AiTier) => api.resetAiOrder(tier.key),
    onSuccess: (data, tier) => {
      saved(data)
      toast.success(`Back to the built-in order for ${tier.title.toLowerCase()}`)
    },
    onError: (e: Error) => toast.error("The order wasn't reset", { description: e.message }),
  })

  const askReset = async (tier: AiTier) => {
    const ok = await confirm({
      title: 'Go back to the built-in order?',
      body: <p>Your order and switches for {tier.title.toLowerCase()} are forgotten. Every provider is on again, in the order NewsAI was built with.</p>,
      confirmLabel: 'Use built-in order',
    })
    if (ok) reset.mutate(tier)
  }

  const items = (tier: AiTier): OrderItem[] =>
    tier.providers.map((p) => ({ key: p.key, name: p.name, on: p.on, ready: p.ready, note: p.ready ? undefined : 'No key set on the server' }))

  return (
    <Card className="p-5">
      <BlockHeading>AI order</BlockHeading>
      <p className="mt-1 text-xs text-faint">
        Which AI is asked first. When it is busy, out of free quota or fails, the next one takes over. Keys are set under Connections. Jobs switched on in
        the Claude card go to Claude (paid) before this list.
      </p>
      {list.isError && <p className="mt-3 text-xs text-danger">Couldn't load the AI order: {(list.error as Error).message}</p>}
      <div className="mt-3 grid grid-cols-2 gap-1 rounded-lg bg-panel-2 p-1" role="tablist" aria-label="Kind of AI task">
        {tiers.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={t.key === tabKey}
            onClick={() => setTabKey(t.key)}
            className={clsx(
              'rounded-md px-2 py-1.5 text-[0.8125rem] transition-colors',
              t.key === tabKey ? 'bg-panel text-ink shadow-sm' : 'text-muted hover:text-ink',
            )}
          >
            {t.title}
            {t.customized && <span className="ml-1 text-accent" title="Your own order">•</span>}
          </button>
        ))}
      </div>
      {tab && (
        <>
          <p className="mt-3 text-xs text-muted">{tab.description}</p>
          <div className="mt-2">
            <ProviderOrder
              // Remount when the saved list changes, so the editor starts from what is saved.
              key={tab.key + tab.providers.map((p) => `${p.key}${p.on ? 1 : 0}`).join('')}
              items={items(tab)}
              customized={tab.customized}
              saving={save.isPending}
              resetting={reset.isPending}
              noun="AI provider"
              onSave={(draft) => save.mutate({ tier: tab, items: draft })}
              onReset={() => void askReset(tab)}
            />
          </div>
          <AiModelsPanel tier={tab.key} />
        </>
      )}
    </Card>
  )
}
