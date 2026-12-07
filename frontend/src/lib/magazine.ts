import { useEffect, useState } from 'react'
import type { MagazineCategory, MagazineOptions } from './types'

/** Stories in one issue (the API refuses more). */
export const MAX_ISSUE_STORIES = 60

export type RangePreset = '7d' | '30d' | 'this-month' | 'last-month' | '90d' | 'any' | 'custom'

export const RANGE_PRESETS: { id: RangePreset; label: string }[] = [
  { id: '7d', label: 'Last 7 days' },
  { id: '30d', label: 'Last 30 days' },
  { id: 'this-month', label: 'This month' },
  { id: 'last-month', label: 'Last month' },
  { id: '90d', label: 'Last 90 days' },
  { id: 'any', label: 'Any time' },
  { id: 'custom', label: 'Custom' },
]

export type MagazineFilters = {
  preset: RangePreset
  from: string
  to: string
  q: string
  categories: number[]
  tags: number[]
}

export type IssueSettings = Omit<MagazineOptions, 'post_ids'>

/** YYYY-MM-DD in local time (toISOString would shift the day for US evenings). */
export function isoDay(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

function addDays(d: Date, n: number): Date {
  const x = new Date(d)
  x.setDate(x.getDate() + n)
  return x
}

export function rangeFor(f: Pick<MagazineFilters, 'preset' | 'from' | 'to'>, today = new Date()): { from?: string; to?: string } {
  switch (f.preset) {
    case '7d':
      return { from: isoDay(addDays(today, -6)), to: isoDay(today) }
    case '30d':
      return { from: isoDay(addDays(today, -29)), to: isoDay(today) }
    case '90d':
      return { from: isoDay(addDays(today, -89)), to: isoDay(today) }
    case 'this-month':
      return { from: isoDay(new Date(today.getFullYear(), today.getMonth(), 1)), to: isoDay(today) }
    case 'last-month':
      return {
        from: isoDay(new Date(today.getFullYear(), today.getMonth() - 1, 1)),
        to: isoDay(new Date(today.getFullYear(), today.getMonth(), 0)),
      }
    case 'any':
      return {}
    case 'custom':
      return { from: f.from || undefined, to: f.to || undefined }
  }
}

export const DEFAULT_FILTERS: MagazineFilters = { preset: '30d', from: '', to: '', q: '', categories: [], tags: [] }

export const defaultSettings = (): IssueSettings => ({
  title: 'Potomac24 Magazine',
  subtitle: '',
  issue_date: isoDay(new Date()),
  intro: '',
  layout: 'single',
  group_by_section: false,
  full_text: true,
  cover_post_id: null,
  cover_style: 'classic',
  cover_kicker: '',
  cover_color: null,
  cover_lines: true,
  cover_html: '',
  cover_upload_id: null,
  cover_upload_role: 'page',
  qr_code: true,
  qr_vertical: 'bottom',
  qr_horizontal: 'right',
  design_theme: 'classic',
  font_family: 'georgia',
  text_size: 'medium',
})

export function storyDate(iso: string | null): string {
  if (!iso) return ''
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
}

export function fileStem(settings: IssueSettings): string {
  const slug = settings.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60) || 'magazine'
  return `${slug}-${settings.issue_date || isoDay(new Date())}`
}

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = Object.assign(document.createElement('a'), { href: url, download: filename })
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export type TermRow = { id: number; name: string; depth: number; count: number; special?: boolean }

/** Sections as an indented tree (children under their parent), Editor's picks first. */
export function categoryRows(categories: MagazineCategory[]): TermRow[] {
  const ids = new Set(categories.map((c) => c.id))
  const kids = new Map<number, MagazineCategory[]>()
  for (const c of categories) {
    if (c.special) continue
    const parent = ids.has(c.parent) ? c.parent : 0
    kids.set(parent, [...(kids.get(parent) ?? []), c])
  }
  const rows: TermRow[] = categories.filter((c) => c.special).map((c) => ({ id: c.id, name: "Editor's picks", depth: 0, count: c.count, special: true }))
  const walk = (parent: number, depth: number) => {
    for (const c of (kids.get(parent) ?? []).sort((a, b) => a.name.localeCompare(b.name))) {
      rows.push({ id: c.id, name: c.name, depth, count: c.count })
      if (depth < 4) walk(c.id, depth + 1)
    }
  }
  walk(0, 0)
  return rows
}

/** useState that survives leaving the page and coming back (for this browser tab only). */
export function useSessionState<T>(key: string, initial: T | (() => T)) {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = sessionStorage.getItem(key)
      if (raw) return JSON.parse(raw) as T
    } catch {
      /* unavailable or corrupt: start fresh */
    }
    return typeof initial === 'function' ? (initial as () => T)() : initial
  })
  useEffect(() => {
    try {
      sessionStorage.setItem(key, JSON.stringify(value))
    } catch {
      /* storage full or unavailable: keep it in memory */
    }
  }, [key, value])
  return [value, setValue] as const
}

export function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms)
    return () => clearTimeout(t)
  }, [value, ms])
  return debounced
}
