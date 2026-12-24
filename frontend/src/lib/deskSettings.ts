import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import type { NewsStream } from './types'

export const useDeskSettings = () => useQuery({ queryKey: ['desk-settings'], queryFn: api.deskSettings, staleTime: 60_000 })

/** Whether this news is read and written by itself every hour (Settings > Automatic news). General News never is. */
export function useAutoNews(stream: NewsStream): boolean {
  const q = useDeskSettings()
  return stream !== 'general' && Boolean(q.data?.auto_news)
}
