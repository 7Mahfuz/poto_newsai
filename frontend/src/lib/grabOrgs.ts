/**
 * Which organizations Refresh news / Get news / Get social posts read. Kept in this browser, one choice per stream,
 * and shared by every picker on the page (the filter row and the dialogs show the same choice).
 * An empty list means all of them.
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useSyncExternalStore } from 'react'
import { api } from './api'
import type { NewsOrg, NewsStream } from './types'

const key = (stream: NewsStream) => `newsai.grabOrgs.${stream}`
const listeners = new Set<() => void>()

const subscribe = (fn: () => void) => {
  listeners.add(fn)
  const onStorage = (e: StorageEvent) => e.key?.startsWith('newsai.grabOrgs.') && fn() // another tab
  window.addEventListener('storage', onStorage)
  return () => {
    listeners.delete(fn)
    window.removeEventListener('storage', onStorage)
  }
}

const parse = (raw: string | null): string[] => {
  try {
    const v = JSON.parse(raw ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

export const useNewsOrgs = (stream: NewsStream) =>
  useQuery({ queryKey: ['desk-orgs', stream], queryFn: () => api.deskOrgs(stream), staleTime: 5 * 60_000, select: (r) => r.orgs })

export interface OrgChoice {
  /** Every organization that can be read (empty while loading). */
  orgs: NewsOrg[]
  loading: boolean
  /** The chosen ones still on the list; empty = all. */
  ids: string[]
  chosen: NewsOrg[]
  all: boolean
  set: (ids: string[]) => void
  /** "all 87 organizations", "TEDCO", "TEDCO and MIPS", "5 organizations" */
  label: string
}

export function useOrgChoice(stream: NewsStream): OrgChoice {
  const raw = useSyncExternalStore(subscribe, () => localStorage.getItem(key(stream)))
  const q = useNewsOrgs(stream)
  const orgs = useMemo(() => q.data ?? [], [q.data])
  const saved = useMemo(() => parse(raw), [raw])
  const chosen = useMemo(() => {
    const byId = new Map(orgs.map((o) => [o.id, o]))
    return saved.map((id) => byId.get(id)).filter((o): o is NewsOrg => !!o)
  }, [saved, orgs])
  // Saved names that left the list are dropped; choosing every one is the same as all.
  const all = chosen.length === 0 || chosen.length === orgs.length
  const noun = stream === 'general' ? 'website' : 'organization'
  const label = all
    ? orgs.length
      ? `all ${orgs.length} ${noun}s`
      : `all ${noun}s`
    : chosen.length === 1
      ? chosen[0].name
      : chosen.length === 2
        ? `${chosen[0].name} and ${chosen[1].name}`
        : `${chosen.length} ${noun}s`
  return {
    orgs,
    loading: q.isPending,
    ids: all ? [] : chosen.map((o) => o.id),
    chosen: all ? [] : chosen,
    all,
    label,
    set: (ids) => {
      localStorage.setItem(key(stream), JSON.stringify(ids.length === orgs.length ? [] : ids))
      listeners.forEach((fn) => fn())
    },
  }
}
