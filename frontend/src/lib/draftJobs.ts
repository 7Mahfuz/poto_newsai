import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { DraftJob } from './types'

export const isActive = (j: DraftJob) => j.status === 'queued' || j.status === 'running'

/** Stories being written in the background. Polls every few seconds only while one is in progress. */
export function useDraftJobs() {
  return useQuery({
    queryKey: ['draft-jobs'],
    queryFn: api.draftJobs,
    refetchInterval: (q) => (q.state.data?.some(isActive) ? 4000 : false),
    refetchOnWindowFocus: true,
  })
}
