import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PauseCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { Card, Eyebrow, Toggle } from './ui'

const useDeskSettings = () => useQuery({ queryKey: ['desk-settings'], queryFn: api.deskSettings, staleTime: 60_000 })

/** Settings: whether the hourly run also reads the free public sources (off: only the Potomac24 list). */
export function FreeSourcesCard() {
  const qc = useQueryClient()
  const q = useDeskSettings()
  const set = useMutation({
    mutationFn: api.setDeskSettings,
    onSuccess: (r) => {
      qc.setQueryData(['desk-settings'], r)
      toast.success(r.free_sources ? 'Free sources switched on' : 'Free sources paused', {
        description: r.free_sources
          ? 'From the next hourly check, the feeds on the Sources page are read and grouped into stories again.'
          : 'The hourly check reads only the Potomac24 list.',
      })
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const on = Boolean(q.data?.free_sources)
  return (
    <Card className="p-5">
      <Eyebrow>Hourly check</Eyebrow>
      <p className="mt-2 text-sm text-muted">
        Every hour NewsAI reads the Potomac24 list and writes drafts on the <Link to="/desk" className="text-accent hover:underline">Potomac24 Daily Desk</Link>.
      </p>
      <label className="mt-4 flex items-start gap-3 text-sm">
        <Toggle checked={on} onChange={(v) => set.mutate(v)} label="Also read the free public sources" />
        <span>
          <span className="font-medium text-ink">Also read the free public sources</span>
          <span className="block text-xs text-faint">
            The feeds on the Sources page (NPR, PBS, government press releases …), grouped into Stories. {on ? 'On.' : 'Paused.'}
          </span>
        </span>
      </label>
    </Card>
  )
}

/** Sources and Stories: say plainly that the hourly run isn't reading these right now. */
export function FreeSourcesPaused() {
  const q = useDeskSettings()
  if (!q.data || q.data.free_sources) return null
  return (
    <Card className="mb-6 flex items-start gap-3 px-5 py-3 text-sm text-muted">
      <PauseCircle className="mt-0.5 size-4 shrink-0 text-accent" />
      <span>
        <span className="font-medium text-ink">Paused in the hourly check.</span> NewsAI now works from the Potomac24 list: see the{' '}
        <Link to="/desk" className="text-accent hover:underline">Potomac24 Daily Desk</Link>. You can still scan and write by hand here. To have these
        feeds read every hour again, switch them on in <Link to="/settings" className="text-accent hover:underline">Settings</Link>.
      </span>
    </Card>
  )
}
