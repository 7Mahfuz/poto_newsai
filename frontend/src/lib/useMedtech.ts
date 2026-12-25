import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { plural } from './format'
import { medtechApi } from './medtech'

const KEY = ['medtech']

/** The Maryland MedTech list and its update status; the list is loaded again when a running update finishes. */
export function useMedtech() {
  const qc = useQueryClient()
  const data = useQuery({ queryKey: KEY, queryFn: medtechApi.overview })
  const status = useQuery({ queryKey: [...KEY, 'status'], queryFn: medtechApi.status, refetchInterval: (q) => (q.state.data?.running ? 2500 : false) })
  const st = status.data ?? data.data?.status
  const wasRunning = useRef(false)
  useEffect(() => {
    if (wasRunning.current && st && !st.running) {
      const r = st.result
      if (r) toast.success('Update finished', { description: `${plural(r.new_people ?? 0, 'new person', 'new people')}, ${plural(r.profiles ?? 0, 'profile')} read, ${plural((r.org_links ?? 0) + (r.people_links ?? 0), 'new link')}.` })
      qc.invalidateQueries({ queryKey: KEY })
    }
    wasRunning.current = Boolean(st?.running)
  }, [st, qc])
  return { data, st }
}
