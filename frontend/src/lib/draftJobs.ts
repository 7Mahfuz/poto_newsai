import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { DraftJob } from './types'

/** Being written right now, or waiting its turn. */
export const isWriting = (j: DraftJob) => j.status === 'queued' || j.status === 'running'
/** Waiting for the AI (rate-limited): starts again by itself. */
export const isWaiting = (j: DraftJob) => j.status === 'waiting'
/** Not finished yet: being written or waiting for the AI. */
export const isActive = (j: DraftJob) => isWriting(j) || isWaiting(j)

/** Stories being written in the background. Polls every few seconds while one is being written, and
 * every half minute while some only wait for the AI (they start again by themselves). */
export function useDraftJobs() {
  return useQuery({
    queryKey: ['draft-jobs'],
    queryFn: api.draftJobs,
    refetchInterval: (q) => (q.state.data?.some(isWriting) ? 4000 : q.state.data?.some(isWaiting) ? 30_000 : false),
    refetchOnWindowFocus: true,
  })
}
