import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { Button } from './ui'

/** What a run does, in plain words (shown as the tooltip wherever the button appears). */
export const RUN_EXPLAINER =
  'Reads the whole Potomac24 list now and writes drafts for its fresh news (and the followed free sources, when switched on in Settings). To read only some organizations, use Refresh news on the review page. Drafts appear in the Potomac24 News Review.'

export function RunButton({ running, size = 'md', variant = 'primary' }: { running?: boolean; size?: 'sm' | 'md'; variant?: 'primary' | 'outline' }) {
  const qc = useQueryClient()
  const run = useMutation({
    mutationFn: api.runNow,
    onSuccess: (r) => {
      toast.success('Collecting new articles', { description: `${r.message} New drafts will show up in the Potomac24 News Review.` })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
      qc.invalidateQueries({ queryKey: ['runs'] })
    },
    onError: (e: Error) => toast.error("Collection didn't start", { description: e.message }),
  })
  return (
    <Button
      variant={variant}
      tip={{ title: 'Collect new articles now', description: RUN_EXPLAINER, effect: 'hero' }}
      disabledReason={running ? 'A collection run is already in progress.' : undefined}
      size={size}
      loading={run.isPending}
      disabled={running}
      icon={<Play className="size-4 fill-current" />}
      onClick={() => run.mutate()}
    >
      {running ? 'Collecting…' : 'Collect new articles now'}
    </Button>
  )
}
