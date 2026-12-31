import { useMutation, useQueryClient } from '@tanstack/react-query'
import { PauseCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { useConfirm } from '../lib/confirm'
import { useDeskSettings } from '../lib/deskSettings'
import type { DeskSettings } from '../lib/types'
import { Card, BlockHeading, Toggle } from './ui'

/**
 * Settings: Automatic news (off by default: nothing is read or written by itself; editors choose the organizations
 * and press Refresh news), and whether a check also reads the free public sources.
 */
export function FreeSourcesCard() {
  const qc = useQueryClient()
  const confirm = useConfirm()
  const q = useDeskSettings()
  const set = useMutation({
    mutationFn: api.setDeskSettings,
    onSuccess: (r, body) => {
      qc.setQueryData(['desk-settings'], r)
      for (const key of ['desk', 'dashboard']) qc.invalidateQueries({ queryKey: [key] })
      if (body.auto_news !== undefined)
        toast.success(r.auto_news ? 'Automatic news switched on' : 'Automatic news switched off', {
          description: r.auto_news
            ? 'Within the hour NewsAI starts reading the whole Potomac24 list and the Maryland MedTech pages and writing drafts by itself, every hour.'
            : 'Nothing is read or written by itself any more. Choose the organizations and press Refresh news on the review page.',
        })
      else
        toast.success(r.free_sources ? 'Free sources switched on' : 'Free sources paused', {
          description: r.free_sources
            ? 'When news is checked, the feeds on the Sources page are read and grouped into stories again.'
            : 'Checks read only the Potomac24 list.',
        })
    },
    onError: (e: Error) => toast.error("That didn't save", { description: e.message }),
  })
  const save = (body: Partial<DeskSettings>) => set.mutate(body)
  const auto = Boolean(q.data?.auto_news)
  const free = Boolean(q.data?.free_sources)

  const switchAuto = async (on: boolean) => {
    if (on) {
      const ok = await confirm({
        title: 'Switch on automatic news?',
        body: 'Every hour NewsAI will read the whole Potomac24 list and write drafts for the fresh news by itself. The Maryland MedTech pages are read every 6 hours, and Scoop Radar will check SEC filings and federal awards every 3 hours. This uses AI quota around the clock.',
        confirmLabel: 'Switch on',
      })
      if (!ok) return
    }
    save({ auto_news: on })
  }

  return (
    <Card className="p-5">
      <BlockHeading>Automatic news</BlockHeading>
      <p className="mt-2 text-sm text-muted">
        {auto ? (
          <>Every hour NewsAI reads the Potomac24 list and writes drafts by itself, on <Link to="/queue" className="font-medium text-accent hover:underline">Potomac24 News Review</Link>. The Maryland MedTech pages are read every 6 hours, and their drafts go to <Link to="/medtech-news" className="font-medium text-accent hover:underline">MedTech News Review</Link>.</>
        ) : (
          <>
            Off: nothing is read or written by itself. On the <Link to="/queue" className="font-medium text-accent hover:underline">review page</Link>, choose the
            organizations under <b className="text-ink">News from</b> and press <b className="text-ink">Refresh news</b> when you want news.
          </>
        )}
      </p>
      <label className="mt-4 flex items-start gap-3 text-sm">
        <Toggle checked={auto} onChange={switchAuto} label="Check for news by itself every hour" />
        <span>
          <span className="font-medium text-ink">Check for news by itself every hour</span>
          <span className="block text-xs text-faint">
            The whole Potomac24 list, drafts for fresh news, and Scoop Radar's checks. {auto ? 'On.' : 'Off.'}
          </span>
        </span>
      </label>
      <label className="mt-4 flex items-start gap-3 text-sm">
        <Toggle checked={free} onChange={(v) => save({ free_sources: v })} label="Also read the free public sources" />
        <span>
          <span className="font-medium text-ink">Also read the free public sources</span>
          <span className="block text-xs text-faint">
            When news is checked (by itself, or with Collect new articles now): the feeds on the Sources page (NPR, PBS, government press
            releases …), grouped into Stories. {free ? 'On.' : 'Paused.'}
          </span>
        </span>
      </label>
    </Card>
  )
}

/** Sources and Stories: say plainly that these feeds aren't read right now. */
export function FreeSourcesPaused() {
  const q = useDeskSettings()
  if (!q.data || (q.data.free_sources && q.data.auto_news)) return null
  return (
    <Card className="mb-6 flex items-start gap-3 px-5 py-3 text-sm text-muted">
      <PauseCircle className="mt-0.5 size-4 shrink-0 text-accent" />
      <span>
        <span className="font-medium text-ink">Not read by itself.</span>{' '}
        {q.data.free_sources
          ? 'Automatic news is off, so these feeds are read only when you press Collect new articles now.'
          : <>NewsAI works from the Potomac24 list: see <Link to="/queue" className="font-medium text-accent hover:underline">Potomac24 News Review</Link>.</>}{' '}
        You can still scan and write by hand here. To change this, see <Link to="/settings" className="font-medium text-accent hover:underline">Settings</Link>.
      </span>
    </Card>
  )
}
