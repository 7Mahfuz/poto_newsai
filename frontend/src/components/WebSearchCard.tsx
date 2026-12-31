import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Search } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { ProviderOrder, type OrderItem } from './ProviderOrder'
import { Button, Card, BlockHeading, Input, Select } from './ui'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { easternDate, host } from '../lib/format'
import type { WebSearchList } from '../lib/types'

/** Settings: the web searches used to find a story on other sites (no AI): which are on and in what order, and a
 *  test box for a new key or a SearXNG server. Keys live in .env; none are shown here. */
export function WebSearchCard() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const list = useQuery({ queryKey: ['web-search'], queryFn: api.webSearchProviders })
  const saved = (data: WebSearchList) => qc.setQueryData(['web-search'], data)
  const save = useMutation({
    mutationFn: (items: OrderItem[]) =>
      // Only providers that are set up carry a switch: one waiting for its key keeps its default for when the key arrives.
      api.saveWebSearch(items.map((i) => i.key), Object.fromEntries(items.filter((i) => i.ready).map((i) => [i.key, i.on]))),
    onSuccess: (data) => {
      saved(data)
      toast.success('Web searches saved', { description: 'The order and switches apply at once.' })
    },
    onError: (e: Error) => toast.error("The web searches weren't saved", { description: e.message }),
  })
  const reset = useMutation({
    mutationFn: api.resetWebSearch,
    onSuccess: (data) => {
      saved(data)
      toast.success('Back to the built-in web searches')
    },
    onError: (e: Error) => toast.error("The web searches weren't reset", { description: e.message }),
  })
  const askReset = async () => {
    const ok = await confirm({
      title: 'Go back to the built-in web searches?',
      body: <p>Your order and switches are forgotten. The order and on/off choices from the server's .env file apply again.</p>,
      confirmLabel: 'Use built-in',
    })
    if (ok) reset.mutate()
  }
  const askBeforeCredit = async (item: OrderItem) => {
    if (!list.data?.providers.find((p) => p.key === item.key)?.costs_credit) return true
    return confirm({
      title: `Switch on ${item.name}?`,
      body: <p>Each search uses a little Apify credit (about $0.0045) and takes about a minute, so story lookups that include it become slower.</p>,
      confirmLabel: 'Switch on',
    })
  }
  const [query, setQuery] = useState('Maryland startup raises seed funding')
  const [provider, setProvider] = useState('')
  const test = useMutation({ mutationFn: () => api.webSearchTest(query.trim(), provider || undefined) })
  const providers = list.data?.providers ?? []
  const items: OrderItem[] = providers.map((p) => ({ key: p.key, name: p.name, on: p.on, ready: p.ready, note: p.needs }))
  const on = providers.filter((p) => p.on)
  const tooShort = query.trim().length < 3
  return (
    <Card className="p-5">
      <BlockHeading>Web search</BlockHeading>
      <p className="mt-1 text-xs text-faint">
        Finds a story on other news sites (Review page, On the web; social posts with no readable link). No AI. Every search that is
        on runs at the same time; the order decides whose results are listed first. Keys are set in <code className="font-mono">.env</code>.
      </p>
      {list.isError && <p className="mt-3 text-xs text-danger">Couldn't load the search list: {(list.error as Error).message}</p>}
      {list.data && (
        <div className="mt-3">
          <ProviderOrder
            key={providers.map((p) => `${p.key}${p.on ? 1 : 0}`).join('')}
            items={items}
            customized={list.data.customized}
            saving={save.isPending}
            resetting={reset.isPending}
            noun="web search"
            onSave={(draft) => save.mutate(draft)}
            onReset={() => void askReset()}
            beforeSwitchOn={askBeforeCredit}
          />
        </div>
      )}
      <form
        className="mt-4 space-y-2 border-t border-line-soft pt-4"
        onSubmit={(e) => {
          e.preventDefault()
          if (!tooShort) test.mutate()
        }}
      >
        <p className="text-xs text-muted">Try a search</p>
        <Input value={query} onChange={(e) => setQuery(e.target.value)} aria-label="Search words" maxLength={200} />
        <div className="flex gap-2">
          <Select value={provider} onChange={(e) => setProvider(e.target.value)} aria-label="Which search" className="flex-1">
            <option value="">All that are on ({on.length})</option>
            {on.map((p) => (
              <option key={p.key} value={p.key}>{p.name}</option>
            ))}
          </Select>
          <Button
            type="submit"
            size="sm"
            icon={<Search className="size-3.5" />}
            loading={test.isPending}
            disabled={tooShort || on.length === 0}
            disabledReason={on.length === 0 ? 'No web search is on. Switch one on above, or add its key in .env.' : tooShort ? 'Type at least 3 letters.' : undefined}
          >
            Search
          </Button>
        </div>
      </form>
      {test.isError && <p className="mt-2 text-xs text-danger">{(test.error as Error).message}</p>}
      {test.data && (
        <div className="mt-3 space-y-2 text-xs">
          <p className="text-muted">
            {test.data.hits.length} results from {test.data.used.length} {test.data.used.length === 1 ? 'search' : 'searches'}
          </p>
          {Object.entries(test.data.errors).map(([p, msg]) => (
            <p key={p} className="text-danger">{providers.find((x) => x.key === p)?.name ?? p}: {msg}</p>
          ))}
          <ul className="max-h-72 space-y-1.5 overflow-y-auto">
            {test.data.hits.map((h) => (
              <li key={h.url}>
                <a href={h.url} target="_blank" rel="noreferrer" className="text-ink hover:underline">{h.title || h.url}</a>
                <p className="text-faint">
                  {h.source || host(h.url)}
                  {h.published_at && ` · ${easternDate(h.published_at)}`} · {h.providers.join(', ')}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  )
}
