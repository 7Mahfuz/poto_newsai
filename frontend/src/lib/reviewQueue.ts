/**
 * The drafts the editor is working through: the ones on the review page they came from, in its order. The story page
 * uses it for Previous / Next, for opening the next draft after a decision, and for going back to the same list
 * (tab, dates, filters and page kept). One per browser tab; it survives a reload.
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useReducer } from 'react'
import { api } from './api'
import { neighbour } from './queueOrder'
import { streamOf } from './streams'
import type { NewsStream } from './types'

const KEY = 'newsai.reviewQueue'

export interface ReviewQueue {
  stream: NewsStream
  /** The review page's address with its filters. */
  url: string
  ids: number[]
  /** Approved, rejected or deleted since the list was opened: skipped by Next. */
  done: number[]
}

export function saveReviewQueue(q: Omit<ReviewQueue, 'done'> & { done?: number[] }) {
  try {
    sessionStorage.setItem(KEY, JSON.stringify({ done: [], ...q }))
  } catch {
    /* Previous / Next then use the newest drafts */
  }
}

/** Start from the newest drafts (the dashboard's links don't come from a filtered list). */
export const clearReviewQueue = () => sessionStorage.removeItem(KEY)

function load(): ReviewQueue | null {
  try {
    const q = JSON.parse(sessionStorage.getItem(KEY) ?? 'null')
    return q && typeof q.url === 'string' && Array.isArray(q.ids) && Array.isArray(q.done) ? q : null
  } catch {
    return null
  }
}

/** Every draft waiting, newest first: used when the story wasn't opened from a review page. */
export const allDraftsUrl = (stream: NewsStream) => `${streamOf(stream).path}?status=draft&checked=all&days=all&sort=written`

export function useReviewQueue(stream: NewsStream, id: number) {
  const [version, reload] = useReducer((n: number) => n + 1, 0)
  const saved = useMemo(() => {
    void version
    const q = load()
    return q && q.stream === stream && q.ids.includes(id) ? q : null
  }, [stream, id, version])
  const newest = useQuery({
    queryKey: ['review-queue', stream],
    queryFn: () => api.articles({ stream, status: 'draft', sort: 'written', size: 50 }),
    enabled: !saved,
    staleTime: 60_000,
    select: (r) => r.items.map((a) => a.id),
  })
  const q: ReviewQueue = saved ?? { stream, url: allDraftsUrl(stream), ids: newest.data ?? [], done: [] }
  const mark = (done: number[]) => {
    saveReviewQueue({ ...q, done })
    reload()
  }
  return {
    url: q.url,
    position: q.ids.indexOf(id) + 1,
    total: q.ids.length,
    prev: neighbour(q.ids, q.done, id, -1),
    next: neighbour(q.ids, q.done, id, 1),
    markDone: () => mark([...q.done.filter((x) => x !== id), id]),
    unmark: () => mark(q.done.filter((x) => x !== id)),
  }
}
