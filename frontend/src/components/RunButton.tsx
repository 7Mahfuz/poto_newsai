import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { Button } from './ui'

export function RunButton({ running, size = 'md' }: { running?: boolean; size?: 'sm' | 'md' }) {
  const qc = useQueryClient()
  const run = useMutation({
    mutationFn: api.runNow,
    onSuccess: (r) => {
      toast.success(r.mode === 'github' ? 'Pipeline started on GitHub Actions' : 'Pipeline started', { description: r.message })
      qc.invalidateQueries({ queryKey: ['dashboard'] })
      qc.invalidateQueries({ queryKey: ['runs'] })
    },
    onError: (e: Error) => toast.error("Pipeline didn't start", { description: e.message }),
  })
  return (
    <Button
      variant="primary"
      size={size}
      loading={run.isPending}
      disabled={running}
      icon={<Play className="size-4 fill-current" />}
      onClick={() => run.mutate()}
    >
      {running ? 'Pipeline running…' : 'Run pipeline now'}
    </Button>
  )
}
