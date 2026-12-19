import { useMutation, useQuery } from '@tanstack/react-query'
import { clsx } from 'clsx'
import { Search } from 'lucide-react'
import { useState } from 'react'
import { Button, Card, Eyebrow, Input, Select } from './ui'
import { api } from '../lib/api'
import { easternDate, host } from '../lib/format'

/** Settings: the web searches used to find a story on other sites (no AI), which are on, and a test box for a
 *  new key or a SearXNG server. Keys live in .env; none are shown here. */
export function WebSearchCard() {
  const list = useQuery({ queryKey: ['web-search'], queryFn: api.webSearchProviders })
  const [query, setQuery] = useState('Maryland startup raises seed funding')
  const [provider, setProvider] = useState('')
  const test = useMutation({ mutationFn: () => api.webSearchTest(query.trim(), provider || undefined) })
  const providers = list.data?.providers ?? []
  const on = providers.filter((p) => p.on)
  const tooShort = query.trim().length < 3
  return (
    <Card className="p-5">
      <Eyebrow>Web search</Eyebrow>
      <p className="mt-1 text-xs text-faint">
        Finds a story on other news sites (Review page, On the web; social posts with no readable link). No AI. Asked in
        this order; set them in <code className="font-mono">.env</code>.
      </p>
      {list.isError && <p className="mt-3 text-xs text-danger">Couldn't load the search list: {(list.error as Error).message}</p>}
      <ul className="mt-3 space-y-2">
        {providers.map((p) => (
          <li key={p.key} className="flex items-start gap-2.5 text-sm">
            <span className={clsx('mt-1.5 size-2 shrink-0 rounded-full', p.on ? 'bg-success' : 'bg-line')} />
            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className={p.on ? 'text-ink' : 'text-muted'}>{p.name}</span>
                <span className={clsx('font-mono text-[0.6875rem]', p.on ? 'text-success' : 'text-faint')}>{p.on ? 'on' : 'off'}</span>
              </div>
              {!p.on && <p className="text-xs text-faint">{p.needs}</p>}
            </div>
          </li>
        ))}
      </ul>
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
            disabledReason={on.length === 0 ? 'No web search is on. Set one in .env.' : tooShort ? 'Type at least 3 letters.' : undefined}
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
