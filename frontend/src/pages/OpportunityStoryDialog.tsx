import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Sparkles, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Tip } from '../components/Tooltip'
import { Button, Field, Select, Textarea } from '../components/ui'
import { api } from '../lib/api'
import { friendlyAiError, plural } from '../lib/format'
import { deadlineLabel, eventWhen } from '../lib/opportunities'
import type { Opportunity, Tone } from '../lib/types'

/** Write a news draft from Live cards: one card makes a story about it, several make one roundup.
 *  It is written in the background and lands in the Potomac24 News Review. */
export function OpportunityStoryDialog({
  cards,
  today,
  onRemove,
  onClose,
  onStarted,
}: {
  cards: Opportunity[]
  today: Date
  onRemove: (o: Opportunity) => void
  onClose: () => void
  onStarted: () => void
}) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const ref = useRef<HTMLDialogElement>(null)
  const [tone, setTone] = useState<Tone>('neutral')
  const [note, setNote] = useState('')
  const roundup = cards.length > 1
  const events = cards.every((o) => o.kind === 'event')
  const written = cards.filter((o) => o.stories.length > 0)

  const write = useMutation({
    mutationFn: () => api.writeOpportunityStory({ ids: cards.map((o) => o.id), tone, note: note.trim() || undefined }),
    onSuccess: () => {
      toast.success('Writing started. Carry on with anything else.', {
        description: "It takes about a minute. You'll get a message when the draft is in the Potomac24 News Review.",
        action: { label: 'See progress', onClick: () => navigate('/queue') },
        duration: 8000,
      })
      qc.invalidateQueries({ queryKey: ['draft-jobs'] })
      onStarted()
    },
    // The dialog stays open with the cards intact, so the editor can just try again.
    onError: (e: Error) => toast.error("Writing didn't start", { description: friendlyAiError(e.message) }),
  })

  useEffect(() => {
    const d = ref.current
    if (d && !d.open) d.showModal()
  }, [])
  useEffect(() => {
    if (cards.length === 0) onClose() // every card was removed from inside the dialog
  }, [cards.length, onClose])

  const close = () => {
    if (!write.isPending) onClose()
  }

  return (
    <dialog
      ref={ref}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
      aria-labelledby="card-story-title"
      className="m-auto w-[min(36rem,calc(100vw-2rem))] rounded-2xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/45 backdrop:backdrop-blur-[2px] motion-safe:open:animate-dialog-in"
    >
      <div className="p-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 id="card-story-title" className="display text-xl font-semibold leading-tight">
              {roundup ? `Write a roundup of ${plural(cards.length, 'card')}` : 'Write a news story'}
            </h2>
            <p className="mt-1 text-sm text-muted">
              {events
                ? roundup
                  ? 'The AI writes one story with a short section for each event, soonest first, each saying when and where and ending with how to register.'
                  : 'The AI writes a short news story: what the event is, who it is for, when and where, the cost and how to register.'
                : roundup
                  ? 'The AI writes one story with a short section for each, soonest deadline first, each ending with how to apply.'
                  : 'The AI writes a short news story: what is on offer, for whom, the deadline and how to apply.'}{' '}
              It uses only the details on the {roundup ? 'cards' : 'card'}, so check them first. The draft goes to the Potomac24 News Review;
              nothing is published until you approve it.
            </p>
          </div>
          <Button
            size="sm"
            variant="ghost"
            aria-label="Close"
            onClick={close}
            disabled={write.isPending}
            disabledReason="Starting…"
            tip={{ title: 'Close', description: 'Go back without writing anything.', shortcut: 'Esc' }}
            icon={<X className="size-4" />}
          />
        </div>

        <ul className="mt-4 max-h-56 divide-y divide-line-soft overflow-y-auto rounded-xl border border-line-soft">
          {cards.map((o) => (
            <li key={o.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <span className="min-w-0 flex-1">
                <span className="block truncate font-medium">{o.title}</span>
                <span className="block truncate text-xs text-faint">
                  {[o.organizer, o.amount, o.kind === 'event' ? eventWhen(o.event_date, o.event_time, today) : deadlineLabel(o, today).text]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </span>
              {cards.length > 1 && (
                <Tip disabled={write.isPending} tip={{ title: 'Leave this one out', description: `Remove “${o.title}” from the roundup.`, disabledReason: 'Starting…' }}>
                  <button
                    type="button"
                    className="shrink-0 rounded p-1 text-faint hover:bg-panel-2 hover:text-ink disabled:opacity-50"
                    aria-label={`Remove “${o.title}”`}
                    disabled={write.isPending}
                    onClick={() => onRemove(o)}
                  >
                    <X className="size-3.5" />
                  </button>
                </Tip>
              )}
            </li>
          ))}
        </ul>
        {written.length > 0 && (
          <p className="mt-2 text-xs text-accent">
            {written.length === cards.length && cards.length === 1
              ? 'A story was already written from this card. Writing again makes a second draft.'
              : `${plural(written.length, 'of these cards already has', 'of these cards already have')} a story. This makes a new draft.`}
          </p>
        )}

        <div className="mt-4 space-y-3">
          <Field label="Style">
            <Select
              value={tone}
              onChange={(e) => setTone(e.target.value as Tone)}
              disabled={write.isPending}
              tip={{ title: 'Writing style', description: 'Length and voice of the story.' }}
            >
              <option value="neutral">Neutral news story</option>
              <option value="explanatory">Explainer (why it matters)</option>
              <option value="brief">Brief (250–350 words)</option>
              <option value="detailed">Detailed (900–1,000 words)</option>
            </Select>
          </Field>
          <Field label="Note to the writer (optional)" hint="E.g. who should apply, or which angle to lead with.">
            <Textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              maxLength={500}
              placeholder={roundup ? 'Aim it at first-time founders in Baltimore' : 'Lead with what this means for women-owned businesses'}
              disabled={write.isPending}
            />
          </Field>
        </div>

        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:items-center sm:justify-end">
          <Button variant="ghost" onClick={close} disabled={write.isPending} tip={{ title: 'Cancel', description: 'Close without writing anything.' }}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={write.isPending}
            icon={<Sparkles className="size-4" />}
            tip={{ title: 'Write and send to Review', description: 'Writes the draft in the background (about a minute) and puts it in the Potomac24 News Review.', effect: 'ai' }}
            onClick={() => write.mutate()}
          >
            {write.isPending ? 'Starting…' : roundup ? 'Write roundup' : 'Write story'}
          </Button>
        </div>
      </div>
    </dialog>
  )
}
