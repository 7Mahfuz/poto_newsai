import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eye, EyeOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../lib/api'
import { ago, plural } from '../lib/format'
import { Dialog } from './Dialog'
import { Button } from './ui'

/** On the story page: records the visit (a draft moves to Checked) and shows who opened the story. */
export function OpenedByButton({ id, draft }: { id: number; draft: boolean }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const views = useQuery({ queryKey: ['story-views', id], queryFn: () => api.storyViews(id) })
  useEffect(() => {
    api.openedStory(id).then(
      (v) => {
        void qc.cancelQueries({ queryKey: ['story-views', id] }) // an answer from before the visit must not replace this one
        qc.setQueryData(['story-views', id], v)
        qc.invalidateQueries({ queryKey: ['articles'] })
      },
      () => {}, // the story still opens; the visit is recorded next time
    )
  }, [id, qc])
  const uncheck = useMutation({
    mutationFn: () => api.uncheckStory(id),
    onSuccess: (v) => {
      qc.setQueryData(['story-views', id], v)
      qc.invalidateQueries({ queryKey: ['articles'] })
      setOpen(false)
      toast.success('Back in In review', { description: 'It moves to Checked again when someone opens it.' })
    },
    onError: (e: Error) => toast.error("That didn't change", { description: e.message }),
  })
  const v = views.data
  if (!v) return null
  return (
    <>
      <Button size="sm" variant="ghost" icon={<Eye className="size-4" />} onClick={() => setOpen(true)}
        tip={{ title: 'Who opened this story', description: v.not_opened ? 'See who has opened it and who has not.' : 'See who has opened it.' }}>
        Opened by {plural(v.opened.length, 'person', 'people')}
      </Button>
      <Dialog open={open} title="Who opened this story" onClose={() => setOpen(false)}>
        <div className="space-y-5 overflow-y-auto px-6 py-5 text-sm">
          <section>
            <h3 className="mb-2 font-semibold">Opened ({v.opened.length})</h3>
            {v.opened.length === 0 && <p className="text-muted">Nobody yet.</p>}
            <ul className="divide-y divide-line-soft">
              {v.opened.map((o, i) => (
                <li key={i} className="flex items-center justify-between gap-3 py-2">
                  <span className="flex min-w-0 items-center gap-2"><Eye className="size-4 shrink-0 text-success" /> <span className="truncate">{o.name}{o.you && ' (you)'}</span></span>
                  <time dateTime={o.last_at} title={new Date(o.last_at).toLocaleString()} className="shrink-0 text-xs text-muted">{ago(o.last_at)}</time>
                </li>
              ))}
            </ul>
          </section>
          {v.not_opened && (
            <section>
              <h3 className="mb-2 font-semibold">Not opened yet ({v.not_opened.length})</h3>
              {v.not_opened.length === 0 && <p className="text-muted">Everyone has opened it.</p>}
              <ul className="divide-y divide-line-soft">
                {v.not_opened.map((o, i) => (
                  <li key={i} className="flex items-center gap-2 py-2 text-muted"><EyeOff className="size-4 shrink-0" /> <span className="truncate">{o.name}{o.you && ' (you)'}</span></li>
                ))}
              </ul>
            </section>
          )}
          {draft && v.checked && (
            <div className="flex justify-end border-t border-line-soft pt-4">
              <Button loading={uncheck.isPending} onClick={() => uncheck.mutate()}
                tip={{ title: 'Mark as not checked', description: 'Move this draft from Checked back to In review.' }}>
                Mark as not checked
              </Button>
            </div>
          )}
        </div>
      </Dialog>
    </>
  )
}
