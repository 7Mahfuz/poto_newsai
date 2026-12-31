import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Command } from 'cmdk'
import { BookOpenText, CalendarDays, FileText, HandCoins, HeartPulse, Layers, LayoutDashboard, Mic, Network, Newspaper, Play, Radar, Radio, Rss, ScrollText, Settings, Trophy, Users } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { CATEGORIES } from '../lib/categories'
import { canManageUsers, useMe } from '../lib/users'

const PAGES = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/queue', label: 'Potomac24 News Review', icon: Newspaper },
  { to: '/medtech-news', label: 'MedTech News Review', icon: Newspaper },
  { to: '/general', label: 'General News Review', icon: Newspaper },
  { to: '/general/brief', label: 'Regional brief', icon: FileText },
  { to: '/stories', label: 'Stories', icon: Layers },
  { to: '/write', label: 'From transcript', icon: ScrollText },
  { to: '/record', label: 'Record & transcribe', icon: Mic },
  { to: '/sources', label: 'Sources', icon: Rss },
  { to: '/radar', label: 'Scoop Radar', icon: Radar },
  { to: '/ecosystem', label: 'Ecosystem Map', icon: Network },
  { to: '/maryland-medtech', label: 'Maryland MedTech', icon: HeartPulse },
  { to: '/live', label: 'Live Event Desk', icon: Radio },
  { to: '/funding', label: 'Funding', icon: HandCoins },
  { to: '/pitch-competitions', label: 'Pitch competitions', icon: Trophy },
  { to: '/events', label: 'Events', icon: CalendarDays },
  { to: '/magazine', label: 'Magazine setup', icon: BookOpenText },
  { to: '/users', label: 'Users', icon: Users, managers: true },
  { to: '/settings', label: 'Settings & prompts', icon: Settings },
]

export function CommandPalette({ open, setOpen }: { open: boolean; setOpen: (v: boolean) => void }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const role = useMe().data?.role
  const [search, setSearch] = useState('')
  const articles = useQuery({
    queryKey: ['palette-articles', search],
    queryFn: () => api.articles({ q: search, size: 8 }),
    enabled: open && search.length > 1,
  })

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault()
        setOpen(!open)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, setOpen])

  const go = (to: string) => {
    setOpen(false)
    setSearch('')
    navigate(to)
  }

  return (
    <Command.Dialog
      open={open}
      onOpenChange={setOpen}
      label="Command menu"
      shouldFilter={!search || search.length < 2}
      overlayClassName="fixed inset-0 z-50 bg-canvas/70 backdrop-blur-sm"
      contentClassName="fixed left-1/2 top-[18%] z-50 w-[min(620px,calc(100vw-32px))] -translate-x-1/2 overflow-hidden rounded-2xl border border-line bg-panel shadow-2xl"
    >
      <Command.Input
        value={search}
        onValueChange={setSearch}
        placeholder="Search drafts, jump to a page, or collect new articles…"
        className="h-14 w-full border-b border-line bg-transparent px-5 text-[0.9375rem] text-ink placeholder:text-faint focus:outline-none"
      />
      <Command.List className="max-h-[360px] overflow-y-auto p-2">
        <Command.Empty className="px-4 py-8 text-center text-sm text-muted">No matches.</Command.Empty>
        {articles.data && articles.data.items.length > 0 && (
          <Command.Group heading="Drafts" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[0.6875rem] [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-widest [&_[cmdk-group-heading]]:text-faint">
            {articles.data.items.map((a) => (
              <Item key={a.id} value={`article-${a.id}-${a.headline}`} onSelect={() => go(`/review/${a.id}`)}>
                <FileText className="size-4 text-faint" />
                <span className="truncate">{a.headline}</span>
              </Item>
            ))}
          </Command.Group>
        )}
        <Command.Group heading="Go to" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[0.6875rem] [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-widest [&_[cmdk-group-heading]]:text-faint">
          {PAGES.filter((p) => !p.managers || canManageUsers(role)).map((p) => (
            <Item key={p.to} value={p.label} onSelect={() => go(p.to)}>
              <p.icon className="size-4 text-faint" />
              {p.label}
            </Item>
          ))}
        </Command.Group>
        <Command.Group heading="Browse topic" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[0.6875rem] [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-widest [&_[cmdk-group-heading]]:text-faint">
          {CATEGORIES.map((c) => (
            <Item key={c.name} value={`topic ${c.name}`} onSelect={() => go(`/queue?status=&category=${encodeURIComponent(c.name)}`)}>
              <c.icon className="size-4 text-faint" />
              {c.name} drafts
            </Item>
          ))}
        </Command.Group>
        <Command.Group heading="Actions" className="[&_[cmdk-group-heading]]:px-3 [&_[cmdk-group-heading]]:py-2 [&_[cmdk-group-heading]]:font-mono [&_[cmdk-group-heading]]:text-[0.6875rem] [&_[cmdk-group-heading]]:uppercase [&_[cmdk-group-heading]]:tracking-widest [&_[cmdk-group-heading]]:text-faint">
          <Item
            value="Collect new articles now (run pipeline)"
            onSelect={async () => {
              setOpen(false)
              try {
                const r = await api.runNow()
                toast.success('Collecting new articles', { description: r.message })
                qc.invalidateQueries({ queryKey: ['dashboard'] })
              } catch (e) {
                toast.error("Collection didn't start", { description: (e as Error).message })
              }
            }}
          >
            <Play className="size-4 text-accent" />
            Collect new articles now
          </Item>
        </Command.Group>
      </Command.List>
    </Command.Dialog>
  )
}

function Item({ children, value, onSelect }: { children: React.ReactNode; value: string; onSelect: () => void }) {
  return (
    <Command.Item
      value={value}
      onSelect={onSelect}
      className="flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2.5 text-sm text-ink data-[selected=true]:bg-panel-2 data-[selected=true]:text-accent"
    >
      {children}
    </Command.Item>
  )
}
